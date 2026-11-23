# ruff: noqa: F811
"""Three things that make a simulated call sound like a real one: recorded ambient noise, a bad line the caller
hears too, and the caller's accent.

* ``conditions.ambient`` names a recorded clip (``app/simulation/ambient/``) that replaces the synthetic noise. It is
  mixed in at the noise level's SNR (18, 12 or 8 dB below the caller's speech) and loops for as long as the call lasts.
* ``conditions.both_ways`` applies the same levels to the agent's audio on its way to the caller, with its own seed,
  so the caller hears the bad line as well. The recording's agent channel is what the caller heard.
* ``conditions.accent`` (``indian``, ``british``, ``american``, ``australian``) tells the caller which English accent
  to speak with. Gemini's voices carry no accent label, so the accent comes from the instructions only.

Contract these tests set for the new code:
  * ``app.simulation.ambient``: ``available() -> tuple[str, ...]`` (at least four names), ``load(name) -> list[int]``
    (mono PCM16 samples at 24 kHz, at least 5 s) and ``start_offset(name, seed) -> int`` (where in the clip the call
    starts). With ambient on, sample ``i`` of the stream gets ``clip[(start_offset + i) % len(clip)]`` scaled so that
    the whole clip has the RMS the SNR asks for.
  * ``LineConditions`` has ``ambient: str | None`` and ``both_ways: bool``; ``Conditions`` (the API) has those and
    ``accent``. An ambient clip needs a noise level of 1 to 3 (it is mixed at that level).
  * ``app.simulation.live.plan_for(scenario, agent_version, trial)`` returns the call's plan with ``to_agent`` and
    ``to_caller`` ``LineConditioner`` objects, ``pacing`` and ``speed``. ``to_caller`` is clean unless ``both_ways``.
  * ``instructions()`` adds "<Accent> English accent" to the caller's instructions when an accent is set.

The offline tests are free. The live ones (RUN_LIVE=1) spend real money and need the agent on port 8001.
"""

from __future__ import annotations

import array
import math
import os
import wave
from pathlib import Path
from typing import Any

import av
import pytest

from app.judge.base import DEFAULT_MODELS
from app.simulation import ambient
from app.simulation.base import Scenario
from app.simulation.characters import character_by_id
from app.simulation.conditions import NOISE_SNR_DB, LineConditions
from app.simulation.live import instructions, plan_for
from tests.conftest import add_rule
from tests.test_line_conditions import quiet_floor, rms, run, samples_of, sine_frames, speech_with_gaps
from tests.test_live_simulation_api import API, SHOES_GOAL, live_settings, play  # noqa: F401

SEED = 7
RATE = 24000
FRAME_SAMPLES = RATE // 50

live = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="spends real money; set RUN_LIVE=1 to run")


# ── helpers ──────────────────────────────────────────────────────────────


def correlation(a: list[float], b: list[float]) -> float:
    mean_a, mean_b = sum(a) / len(a), sum(b) / len(b)
    num = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b, strict=True))
    den = math.sqrt(sum((x - mean_a) ** 2 for x in a) * sum((y - mean_b) ** 2 for y in b))
    return num / den if den else 0.0


def payload(key: str, conditions: dict[str, Any]) -> dict[str, Any]:
    return {
        "key": key, "title": key.title(), "persona": "A shopper phoning an online store.", "goal": SHOES_GOAL,
        "user_script": ["Hello, I have a question about a product."], "character": "priya",
        "expected_tool_calls": [{"name": "search_products", "arguments": {}}], "conditions": conditions,
    }


def scenario(conditions: dict[str, Any]) -> Scenario:
    return Scenario(
        key="shoes", title="Shoes", persona="A shopper phoning an online store.", goal=SHOES_GOAL,
        user_script=("Hello, I have a question about a product.",), conditions=conditions,
    )


def play_with(client: Any, db: Any, key: str, conditions: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    add_rule(db)
    response = client.post(f"{API}/scenarios", json=payload(key, conditions))
    assert response.status_code == 200, response.text
    run_detail, detail = play(client, int(response.json()["id"]))
    assert run_detail["calls"][0]["error"] is None, run_detail["calls"][0]
    assert {t["speaker"] for t in detail["turns"]} == {"agent", "customer"}
    return run_detail, detail


def stereo(client: Any, call_id: str, tmp_path: Path) -> tuple[list[int], list[int]]:
    """The left (caller) and right (agent) channel of a stored recording, at 24 kHz."""
    response = client.get(f"{API}/audio/{call_id}")
    assert response.status_code == 200, response.text
    target = tmp_path / f"{call_id}.bin"
    target.write_bytes(response.content)
    samples = array.array("h")
    with av.open(str(target)) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="stereo", rate=RATE)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                samples.frombytes(bytes(out.planes[0])[: out.samples * 4])
    return list(samples[0::2]), list(samples[1::2])


def floor_of(channel: list[int]) -> float:
    """The level a quarter of a channel's 20 ms frames fall below. A stalled connection leaves a few percent of
    all-zero frames (nothing arrived), so the very quietest frames say nothing about the line."""
    frames = [channel[i:i + FRAME_SAMPLES] for i in range(0, len(channel) - FRAME_SAMPLES + 1, FRAME_SAMPLES)]
    levels = sorted(rms(f) for f in frames)
    return levels[len(levels) // 4]


# ── 1. ambient noise from recorded clips ─────────────────────────────────


def test_there_are_at_least_four_ambient_clips() -> None:
    names = ambient.available()

    assert len(names) >= 4 and len(set(names)) == len(names)


@pytest.mark.parametrize("name", ambient.available())
def test_each_clip_is_real_mono_24khz_audio_of_at_least_five_seconds(name: str) -> None:
    clip = ambient.load(name)

    assert len(clip) >= 5 * RATE
    assert rms(clip) > 100, "not silent"
    assert sum(1 for s in clip if abs(s) >= 32767) < len(clip) // 100, "not clipped"


def test_an_unknown_ambient_clip_is_rejected(client: Any, db: Any) -> None:
    response = client.post(f"{API}/scenarios", json=payload("no_such", {"noise": 2, "ambient": "no_such_place"}))

    assert response.status_code == 422
    assert "ambient" in response.text


def test_ambient_needs_a_noise_level(client: Any, db: Any) -> None:
    response = client.post(f"{API}/scenarios", json=payload("quiet_cafe", {"ambient": ambient.available()[0]}))

    assert response.status_code == 422
    assert "noise" in response.text


def test_a_case_with_ambient_is_stored(client: Any, db: Any) -> None:
    name = ambient.available()[0]

    response = client.post(f"{API}/scenarios", json=payload("with_ambient", {"noise": 2, "ambient": name}))

    assert response.status_code == 200, response.text
    assert response.json()["conditions"]["ambient"] == name


@pytest.mark.parametrize("name", ambient.available())
@pytest.mark.parametrize("level", [1, 2, 3])
def test_the_ambient_clip_sits_at_the_snr_of_the_noise_level(name: str, level: int) -> None:
    """Over 10 s of steady speech the added sound has the RMS the level asks for, within 10%."""
    frames = sine_frames(440, 10, amplitude=4000)
    speech = samples_of(frames)
    target = rms(speech) / (10 ** (NOISE_SNR_DB[level] / 20))  # type: ignore[operator]

    mixed = samples_of(run(LineConditions(noise=level, ambient=name), frames, seed=SEED))
    added = [m - s for m, s in zip(mixed, speech, strict=True)]

    assert rms(added) == pytest.approx(target, rel=0.1)


@pytest.mark.parametrize("name", ambient.available())
def test_what_is_added_is_the_clip_itself_looping_for_the_whole_call(name: str) -> None:
    """In the silent gaps the output follows the clip sample for sample, including past the clip's end."""
    frames = speech_with_gaps(10.0)
    clip = ambient.load(name)
    start = ambient.start_offset(name, SEED)

    out = samples_of(run(LineConditions(noise=2, ambient=name), frames, seed=SEED))

    for second in (0, 9):  # the first gap, and the last, which is past the end of a 5-8 s clip
        first = (second * 50 + 30) * FRAME_SAMPLES
        last = (second * 50 + 50) * FRAME_SAMPLES
        heard = [float(v) for v in out[first:last]]
        expected = [float(clip[(start + i) % len(clip)]) for i in range(first, last)]
        assert correlation(heard, expected) > 0.98, (name, second)


def test_the_same_seed_starts_the_clip_in_the_same_place_and_another_seed_elsewhere() -> None:
    name = ambient.available()[0]

    assert ambient.start_offset(name, 1) == ambient.start_offset(name, 1)
    assert ambient.start_offset(name, 1) != ambient.start_offset(name, 2)
    assert all(0 <= ambient.start_offset(name, seed) < len(ambient.load(name)) for seed in range(20))


@live
def test_a_live_call_with_ambient_noise_stores_both_sides(
    client: Any, db: Any, live_settings: Any
) -> None:
    name = ambient.available()[0]

    _, detail = play_with(client, db, "shoes_ambient", {"noise": 2, "ambient": name})

    assert detail["conditions"]["ambient"] == name and detail["has_recording"] is True


# ── 2. the caller hears the bad line too ─────────────────────────────────


def test_a_case_with_both_ways_is_stored(client: Any, db: Any) -> None:
    response = client.post(f"{API}/scenarios", json=payload("both_ways", {"noise": 2, "both_ways": True}))

    assert response.status_code == 200, response.text
    assert response.json()["conditions"]["both_ways"] is True


def test_the_plan_degrades_the_agents_audio_only_when_both_ways_is_set() -> None:
    frames = speech_with_gaps(4.0)

    one_way = plan_for(scenario({"noise": 3}), "build-a", 1)
    both = plan_for(scenario({"noise": 3, "both_ways": True}), "build-a", 1)

    assert not one_way.to_agent.is_clean and one_way.to_caller.is_clean
    assert not both.to_agent.is_clean and not both.to_caller.is_clean
    assert [one_way.to_caller.push(f) for f in frames] == [[f] for f in frames], "a clean line changes nothing"


def test_the_agent_direction_has_its_own_noise_not_a_copy_of_the_callers() -> None:
    frames = speech_with_gaps(4.0)
    plan = plan_for(scenario({"noise": 3, "both_ways": True}), "build-a", 1)

    to_agent = [out for f in frames for out in plan.to_agent.push(f)]
    to_caller = [out for f in frames for out in plan.to_caller.push(f)]

    assert to_agent != to_caller
    assert quiet_floor(to_caller) > 0, "noise in the gaps of what the caller hears"


def test_the_same_call_gets_the_same_bad_line_every_time() -> None:
    first = plan_for(scenario({"noise": 3, "both_ways": True}), "build-a", 1)
    again = plan_for(scenario({"noise": 3, "both_ways": True}), "build-a", 1)
    frames = speech_with_gaps(2.0)

    assert [first.to_caller.push(f) for f in frames] == [again.to_caller.push(f) for f in frames], "repeatable"


@live
def test_a_live_call_with_both_ways_records_the_bad_line_the_caller_heard(
    client: Any, db: Any, live_settings: Any, tmp_path: Path
) -> None:
    _, detail = play_with(client, db, "shoes_both_ways", {"noise": 2, "both_ways": True})

    caller, agent = stereo(client, detail["call_id"], tmp_path)
    assert floor_of(agent) > 100, "the agent's channel has noise in its pauses: that is what the caller heard"
    assert floor_of(caller) > 100


# ── 3. accents ───────────────────────────────────────────────────────────

ACCENTS = ("indian", "british", "american", "australian")


@pytest.mark.parametrize("accent", ACCENTS)
def test_a_case_with_an_accent_is_stored(client: Any, db: Any, accent: str) -> None:
    response = client.post(f"{API}/scenarios", json=payload(f"accent_{accent}", {"accent": accent}))

    assert response.status_code == 200, response.text
    assert response.json()["conditions"]["accent"] == accent


def test_an_unknown_accent_is_rejected(client: Any, db: Any) -> None:
    response = client.post(f"{API}/scenarios", json=payload("accent_nowhere", {"accent": "martian"}))

    assert response.status_code == 422
    assert "accent" in response.text


@pytest.mark.parametrize("accent", ACCENTS)
def test_the_accent_is_in_the_callers_instructions(accent: str) -> None:
    text = instructions(scenario({"accent": accent}), character_by_id("priya")).lower()

    assert f"{accent} english accent" in text


def test_without_an_accent_the_instructions_name_none() -> None:
    text = instructions(scenario({}), character_by_id("priya")).lower()

    assert "english accent" not in text


def caller_wav(channel: list[int], target: Path) -> bytes:
    with wave.open(str(target), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(array.array("h", channel).tobytes())
    return target.read_bytes()


def named_accent(wav: bytes, api_key: str) -> str:
    """Ask Gemini's audio understanding which English accent a speaker has (a heuristic, not ground truth)."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)  # kept in a name: a temporary client is closed before the request is sent
    reply = client.models.generate_content(
        model=DEFAULT_MODELS["google"],
        contents=[
            types.Part.from_bytes(data=wav, mime_type="audio/wav"),
            "Which accent of English does this speaker have: indian, british, american or australian? "
            "Answer with that one word only.",
        ],
    )
    return (reply.text or "").strip().lower()


@live
@pytest.mark.parametrize("accent", ["indian", "american"])
def test_the_callers_voice_carries_the_accent_when_an_audio_model_listens(
    client: Any, db: Any, live_settings: Any, tmp_path: Path, accent: str
) -> None:
    _, detail = play_with(client, db, f"shoes_{accent}", {"accent": accent})

    caller, _ = stereo(client, detail["call_id"], tmp_path)
    heard = named_accent(caller_wav(caller, tmp_path / "caller.wav"), live_settings.gemini_api_key)

    assert accent in heard, heard
