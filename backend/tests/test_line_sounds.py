"""The line conditions sound like what the UI says, and each one is measured on the call.

The UI offers named options (Background noise: Cafe 18 dB, Street 12 dB, Busy office 8 dB; Second speaker: TV behind,
Talker nearby, Others talking over; and so on). These tests hold the system to those names: each noise level mixes
its own recorded clip at the promised level, each second-speaker level mixes its own recorded speech, every level is
measured on what was sent, and the call log reports it.

Contract these tests set for the new code:
  * Six clips next to the existing ambient ones in ``app/simulation/ambient/``: ``cafe``, ``street``, ``busy_office``
    (noise levels 1, 2, 3) and ``tv_behind``, ``talker_nearby``, ``others_talking_over`` (second-speaker levels 1, 2,
    3), each mono PCM16 at 24 kHz and at least 15 s long.
  * ``app.simulation.conditions.NOISE_SOUND`` and ``SECOND_SPEAKER_SOUND``: the clip for each level (``None`` at 0).
  * ``LineConditioner.checks() -> tuple[ConditionCheck, ...]``: each switched-on condition measured on the frames
    that went in and came out, with its target, what was measured, and ``ok``. A clean line gives ``()``. A condition
    that cannot be measured (a noise level on a call whose caller never paused) is reported with ``ok=False``.
  * ``app.simulation.checks.changed_mind_check(customer_texts) -> ConditionCheck``: ``ok`` when a caller turn after
    the first one corrects what was asked.
  * The call detail's ``conditions_check`` lists the measured checks of every condition and behavior switched on.
  * The UI's option names and its footer say what the system does.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import wave
from pathlib import Path
from typing import Any

import pytest

from app.simulation import ambient
from app.simulation.checks import changed_mind_check
from app.simulation.conditions import (
    FRAME_LOSS,
    JITTER_SECONDS,
    LATENCY_SECONDS,
    NOISE_SNR_DB,
    SECOND_SPEAKER_SHARE,
    LineConditions,
)
from app.simulation.line import LineConditioner
from tests.test_caller_behaviors import live, play_with
from tests.test_line_conditions import (
    API,
    FRAME_BYTES,
    RATE,
    SEED,
    SHOES_GOAL,
    live_settings,  # noqa: F401
    play,
    rms,
    samples_of,
    sine_frames,
    speech_level,
    speech_with_gaps,
)

NOISE_CLIPS = ("cafe", "street", "busy_office")
SPEAKER_CLIPS = ("tv_behind", "talker_nearby", "others_talking_over")
ALL_CLIPS = NOISE_CLIPS + SPEAKER_CLIPS
AMBIENT_DIR = Path(ambient.__file__).parent
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src" / "Pages" / "Simulation"


# ── helpers ──────────────────────────────────────────────────────────────


def db_of(ratio: float) -> float:
    return 20 * math.log10(ratio)


def lag1(values: list[int] | tuple[float, ...]) -> float:
    """Lag-1 autocorrelation: near 0 for hiss, near 1 for low, rumbling sound. It tells one recording from another."""
    mean = sum(values) / len(values)
    centred = [v - mean for v in values]
    energy = sum(v * v for v in centred)
    return sum(a * b for a, b in zip(centred, centred[1:], strict=False)) / energy if energy else 0.0


def speech_then_silence(speech_seconds: float = 2.0, silence_seconds: float = 20.0) -> list[bytes]:
    """The caller speaks (this sets the level the line works from), then says nothing: the sound under it is the line's."""
    return sine_frames(440, speech_seconds) + [bytes(FRAME_BYTES)] * int(silence_seconds * 50)


def under_silence(conditions: LineConditions, seed: int = SEED) -> tuple[list[int], float]:
    """What the line adds while the caller is silent, and the speech level it was set against."""
    frames = speech_then_silence()
    line = LineConditioner(conditions, seed)
    out: list[bytes] = []
    for frame in frames:
        out.extend(line.push(frame))
    out.extend(line.flush())
    speech_frames = int(2.0 * 50)
    return samples_of(out[speech_frames:]), speech_level(frames)


def clip_samples(name: str) -> list[int]:
    return ambient.load(name)


def windows(samples: list[int], seconds: float) -> list[float]:
    size = int(RATE * seconds)
    return [rms(samples[i:i + size]) for i in range(0, len(samples) - size + 1, size)]


# ── 1. the clips ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ALL_CLIPS)
def test_each_sound_is_a_mono_24khz_pcm16_clip_of_at_least_15_seconds(name: str) -> None:
    assert name in ambient.available()
    with wave.open(str(AMBIENT_DIR / f"{name}.wav"), "rb") as clip:
        assert (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) == (1, 2, RATE)
        assert clip.getnframes() / RATE >= 15.0


def test_the_six_sounds_are_six_different_recordings() -> None:
    digests = {hashlib.sha256((AMBIENT_DIR / f"{name}.wav").read_bytes()).hexdigest() for name in ALL_CLIPS}

    assert len(digests) == 6


@pytest.mark.parametrize("name", ALL_CLIPS)
def test_a_clip_is_even_enough_to_hold_its_level(name: str) -> None:
    """The clip is scaled as a whole, so a loud event in one place leaves the rest quieter than the level promises:
    at least 90% of its seconds must sit within 6 dB of its overall level."""
    samples = clip_samples(name)
    overall = rms(samples)
    levels = windows(samples, 1.0)

    even = [w for w in levels if abs(db_of(w / overall)) <= 6.0 if w > 0]

    assert len(even) / len(levels) >= 0.90, (name, len(even), len(levels))


def test_others_talking_over_has_speech_all_the_way_through() -> None:
    """Several voices at once leave no gaps: 95% of its half-seconds are well above its quietest moments."""
    samples = clip_samples("others_talking_over")
    overall = rms(samples)
    levels = windows(samples, 0.5)

    active = [w for w in levels if w >= 0.3 * overall]

    assert len(active) / len(levels) >= 0.95


def test_the_ladders_name_a_clip_for_each_level() -> None:
    from app.simulation.conditions import NOISE_SOUND, SECOND_SPEAKER_SOUND

    assert NOISE_SOUND == (None, *NOISE_CLIPS)
    assert SECOND_SPEAKER_SOUND == (None, *SPEAKER_CLIPS)


# ── 2. noise is the named sound at the named level ───────────────────────


@pytest.mark.parametrize("level", [1, 2, 3])
def test_each_noise_option_mixes_its_own_clip_at_its_level(level: int) -> None:
    gap, level_of_speech = under_silence(LineConditions(noise=level))
    target = level_of_speech / (10 ** (NOISE_SNR_DB[level] / 20))  # type: ignore[operator]
    clip = clip_samples(NOISE_CLIPS[level - 1])

    assert abs(db_of(rms(gap) / target)) <= 2.0, (rms(gap), target)
    assert abs(lag1(gap) - lag1(clip)) <= 0.10, (lag1(gap), lag1(clip))  # that recording, not hiss


# ── 3. the second speaker is the named speech at the named level ─────────


@pytest.mark.parametrize("level", [1, 2, 3])
def test_each_second_speaker_option_mixes_its_own_speech_at_its_share(level: int) -> None:
    gap, level_of_speech = under_silence(LineConditions(second_speaker=level))
    target = SECOND_SPEAKER_SHARE[level] * level_of_speech
    clip = clip_samples(SPEAKER_CLIPS[level - 1])

    assert abs(db_of(rms(gap) / target)) <= 2.0, (rms(gap), target)
    assert abs(lag1(gap) - lag1(clip)) <= 0.10, (lag1(gap), lag1(clip))


def test_noise_and_a_second_speaker_are_both_in_the_mix() -> None:
    gap, level_of_speech = under_silence(LineConditions(noise=2, second_speaker=2))
    noise = level_of_speech / (10 ** (NOISE_SNR_DB[2] / 20))  # type: ignore[operator]
    second = SECOND_SPEAKER_SHARE[2] * level_of_speech

    assert abs(db_of(rms(gap) / math.hypot(noise, second))) <= 2.0


def test_the_second_speaker_is_the_same_for_the_same_seed_and_different_for_another() -> None:
    conditions = LineConditions(second_speaker=3)

    assert under_silence(conditions, seed=1)[0] == under_silence(conditions, seed=1)[0]
    assert under_silence(conditions, seed=1)[0] != under_silence(conditions, seed=2)[0]


# ── 4. every level is measured on what was sent ──────────────────────────


def sent(conditions: LineConditions, frames: list[bytes]) -> LineConditioner:
    line = LineConditioner(conditions, SEED)
    for frame in frames:
        line.push(frame)
    line.flush()
    return line


def long_speech_with_gaps() -> list[bytes]:
    return speech_with_gaps(30.0)


@pytest.mark.parametrize(
    ("conditions", "name", "target", "unit", "tolerance"),
    [
        (LineConditions(noise=2), "noise", None, "rms", 0.25),
        (LineConditions(second_speaker=3), "second_speaker", None, "rms", 0.25),
        (LineConditions(codec=2), "codec", FRAME_LOSS[2], "ratio", 0.01),
        (LineConditions(codec=3), "codec", FRAME_LOSS[3], "ratio", 0.01),
        (LineConditions(latency=1), "latency", LATENCY_SECONDS[1], "seconds", 0.02),
        (LineConditions(latency=3), "latency", LATENCY_SECONDS[3], "seconds", 0.02),
    ],
)
def test_a_condition_is_measured_on_the_frames_and_matches_its_target(
    conditions: LineConditions, name: str, target: float | None, unit: str, tolerance: float
) -> None:
    frames = long_speech_with_gaps()
    (check,) = sent(conditions, frames).checks()

    assert (check.condition, check.unit) == (name, unit)
    assert check.level == getattr(conditions, name)
    assert check.ok, check
    expected = target if target is not None else check.target
    assert expected > 0 and (abs(check.measured - expected) <= tolerance * (expected if unit == "rms" else 1)), check


@pytest.mark.parametrize("level", [1, 2, 3])
def test_jitter_is_measured_as_its_largest_extra_delay(level: int) -> None:
    (check,) = sent(LineConditions(jitter=level), long_speech_with_gaps()).checks()

    assert (check.condition, check.unit, check.target) == ("jitter", "seconds", JITTER_SECONDS[level])
    assert check.ok and 0 < check.measured <= JITTER_SECONDS[level] + 0.001, check


def test_every_switched_on_condition_is_reported_once() -> None:
    conditions = LineConditions(noise=2, second_speaker=1, codec=2, latency=2, jitter=2)

    checks = sent(conditions, long_speech_with_gaps()).checks()

    assert sorted(c.condition for c in checks) == ["codec", "jitter", "latency", "noise", "second_speaker"]
    assert all(c.ok for c in checks), checks


def test_a_clean_line_reports_nothing() -> None:
    assert sent(LineConditions(), long_speech_with_gaps()).checks() == ()


def test_a_level_that_could_not_be_measured_is_flagged_not_passed() -> None:
    """The caller never pauses, so there is no moment to hear the noise in: the check says so instead of passing."""
    (check,) = sent(LineConditions(noise=2), sine_frames(440, 10)).checks()

    assert check.condition == "noise" and check.ok is False


# ── 5. the caller changing their mind is checked, not assumed ────────────


def test_changing_their_mind_is_confirmed_when_a_later_turn_corrects_the_first_ask() -> None:
    check = changed_mind_check(["Hi, I want black running shoes.", "Okay.", "Actually, I changed my mind, brown please."])

    assert (check.condition, check.ok) == ("changes", True)


def test_changing_their_mind_is_not_confirmed_when_the_caller_never_does() -> None:
    check = changed_mind_check(["Hi, I want black running shoes.", "Okay, thanks.", "Great, goodbye."])

    assert check.condition == "changes" and check.ok is False


def test_a_correction_in_the_very_first_turn_does_not_count() -> None:
    check = changed_mind_check(["Actually, hello, I want shoes.", "Thanks, bye."])

    assert check.ok is False


# ── 6. the UI says what the system does ──────────────────────────────────


def ui_levels() -> dict[str, list[str]]:
    script = (
        "import(process.argv[1]).then(m => console.log(JSON.stringify(Object.fromEntries(m.LEVELS.map("
        "([key, , labels]) => [key, labels])))))"
    )
    done = subprocess.run(
        ["node", "-e", script, (FRONTEND / "caseForm.js").as_uri()], capture_output=True, text=True, check=True
    )
    levels: dict[str, list[str]] = json.loads(done.stdout)
    return levels


def test_the_noise_options_are_named_and_measured_as_the_system_plays_them() -> None:
    labels = ui_levels()["noise"]

    assert labels == ["None", "Cafe, 18 dB", "Street, 12 dB", "Busy office, 8 dB"]
    assert [f"{NOISE_SNR_DB[i]:g} dB" in labels[i] for i in (1, 2, 3)] == [True, True, True]  # type: ignore[str-bytes-safe]


def test_every_other_option_says_the_number_the_system_uses() -> None:
    levels = ui_levels()

    assert levels["second_speaker"] == ["None", "TV behind", "Talker nearby", "Others talking over"]
    assert [f"{round(FRAME_LOSS[i] * 100)}%" in levels["codec"][i] for i in (2, 3)] == [True, True]
    assert [f"{round(LATENCY_SECONDS[i] * 1000)} ms" in levels["latency"][i] for i in (1, 2, 3)] == [True] * 3
    assert [f"{round(JITTER_SECONDS[i] * 1000)} ms" in levels["jitter"][i] for i in (1, 2, 3)] == [True] * 3


def test_the_chips_on_a_case_use_the_same_names() -> None:
    source = (FRONTEND / "conditions.js").read_text()

    assert "Busy office" in source and "Call-centre" not in source and "Call centre" not in source


def test_the_footer_describes_live_calls_and_what_is_reported() -> None:
    cases = (FRONTEND / "Cases.jsx").read_text()

    assert "Applies to live calls through GAF. Each level is measured on the call and reported on its call log." in cases
    assert "Applies to generated calls" not in cases


# ── 7. live: the call log reports the measured conditions (spends real money; RUN_LIVE=1) ──


def case_with(key: str, conditions: dict[str, Any]) -> dict[str, Any]:
    return {
        "key": key, "title": key.title(), "persona": "A shopper phoning an online store.", "goal": SHOES_GOAL,
        "user_script": ["Hello, I have a question about a product."], "character": "priya",
        "expected_tool_calls": [{"name": "search_products", "arguments": {}}], "conditions": conditions,
    }


@live
def test_a_live_call_reports_each_condition_measured_on_its_audio(
    client: Any, db: Any, live_settings: Any  # noqa: F811
) -> None:
    response = client.post(f"{API}/scenarios", json=case_with(
        "shoes_line_report", {"noise": 2, "second_speaker": 1, "codec": 3, "latency": 1, "jitter": 1}))
    assert response.status_code == 200, response.text

    run, detail = play(client, int(response.json()["id"]))

    assert run["calls"][0]["error"] is None
    checks = {c["condition"]: c for c in detail["conditions_check"]}
    assert set(checks) == {"noise", "second_speaker", "codec", "latency", "jitter"}
    assert all(c["ok"] for c in checks.values()), checks


@live
def test_a_live_call_on_a_clean_line_reports_no_checks(client: Any, db: Any, live_settings: Any) -> None:  # noqa: F811
    response = client.post(f"{API}/scenarios", json=case_with("shoes_clean_report", {}))
    assert response.status_code == 200, response.text

    run, detail = play(client, int(response.json()["id"]))

    assert run["calls"][0]["error"] is None and detail["conditions_check"] == []


@live
@pytest.mark.parametrize("behavior", ["interrupts", "silence", "fast", "changes"])
def test_a_live_call_reports_each_behavior_as_measured(
    client: Any, db: Any, live_settings: Any, behavior: str  # noqa: F811
) -> None:
    _, detail = play_with(client, db, f"shoes_report_{behavior}", [behavior])

    checks = {c["condition"]: c for c in detail["conditions_check"]}
    assert behavior in checks and checks[behavior]["ok"], checks
