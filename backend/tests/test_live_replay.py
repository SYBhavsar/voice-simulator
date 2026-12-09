# ruff: noqa: F811
"""Replay of a real call against the live agent: the original customer's voice, passed to the agent as it was.

A case promoted from a real call (``replay_mode="strict"``) carries the customer's own clips (``customer_turns``).
With the ``live`` simulator no Gemini caller is used for such a case: the harness plays the customer's original
clips to the real agent, in their original order and words, and the agent answers live. The timing follows the
agent: a clip starts after the agent's reply has finished and the character's gap has passed (or after a patience
limit when the agent says nothing), so a slower or faster agent does not get talked over.

Contract these tests set for the new code:
  * ``app.simulation.replay``:
      - ``load_clips(customer_turns) -> list[ReplayClip]``: each ``ReplayClip`` has ``text``, ``start``, ``end`` (the
        original times) and ``pcm`` (mono PCM16 at 24 kHz, untouched). A clip file that is missing or unreadable
        raises ``SimulationError`` naming the clip: a replay without the original voice is not a replay.
      - ``clip_frames(clip) -> list[bytes]``: the clip as 20 ms frames of 960 bytes, the last one padded with silence.
      - ``ReplayPlan(clips, gap, patience=8.0, settle=2.0)`` decides when the next clip starts:
        ``next_due(now, agent_turn, agent_play_end) -> int | None`` (the index of the clip to start now),
        ``started(index, now)`` (the harness started that clip), ``finished(now, agent_turn, agent_play_end) -> bool``.
        ``agent_turn`` is the index of the agent turn that is playing or last played (-1 before the agent has
        spoken, 0 for its greeting); ``agent_play_end`` is when the agent's audio so far finishes.
  * ``gaf_simulator`` replays a strict case that has clips, without a Gemini key; a case without clips is still
    played by the Gemini caller. A replay call ends as ``replay_finished`` (or ``max_length`` at the cap).
  * ``Scenario`` has ``customer_turns``.

The offline tests are free. The live ones (RUN_LIVE=1) use the real GAF and a real call's clips from
``backend/real_calls/`` (gitignored, skipped when missing); the Gemini caller is not used, only the judge.
"""

from __future__ import annotations

import array
import os
import time
import wave
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import SimulationScenario
from app.simulation.base import Scenario, SimulationError
from app.simulation.conditions import LineConditions
from app.simulation.gaf import gaf_simulator
from app.simulation.live import plan_for
from app.simulation.replay import ReplayPlan, clip_frames, load_clips
from tests.conftest import ORG, add_rule
from tests.test_line_conditions import quiet_floor, run
from tests.test_live_simulation_api import API, caller_pauses, live_settings, play  # noqa: F401

BACKEND = Path(__file__).resolve().parents[1]
REAL_CALL = "0257c5df-fd8d-4159-b615-5881447dbd67"
REAL_CLIPS = ("turn-02-customer.flac", "turn-04-customer.flac", "turn-06-customer.flac")
RATE = 24000
FRAME_BYTES = RATE // 50 * 2
GAP = 0.5

live = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="spends real money; set RUN_LIVE=1 to run")
needs_real_clips = pytest.mark.skipif(
    not all((BACKEND / "real_calls" / REAL_CALL / name).exists() for name in REAL_CLIPS),
    reason="the real call's clips are not on this machine",
)


# ── helpers ──────────────────────────────────────────────────────────────


def write_clip(folder: Path, name: str, samples: list[int]) -> str:
    """A mono 24 kHz WAV clip under ``folder`` (a stand-in for the real calls folder); returns its relative path."""
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(array.array("h", samples).tobytes())
    return name


@pytest.fixture
def clips_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "real_calls"
    folder.mkdir()
    monkeypatch.setenv("REAL_CALLS_DIR", str(folder))
    get_settings.cache_clear()
    return folder


def ramp(count: int, scale: int = 7) -> list[int]:
    return [((i * scale) % 20000) - 10000 for i in range(count)]


def turns_for(names: list[str], starts: list[float]) -> list[dict[str, Any]]:
    return [
        {"text": f"line {i + 1}", "start": start, "end": start + 1.0, "clip": name, "suspect": False}
        for i, (name, start) in enumerate(zip(names, starts, strict=True))
    ]


def strict_scenario(customer_turns: list[dict[str, Any]], conditions: dict[str, Any] | None = None) -> Scenario:
    return Scenario(
        key="replay", title="Replay", persona="The caller from a real call.", goal="Replay it.",
        user_script=tuple(t["text"] for t in customer_turns), character="orig", replay_mode="strict",
        customer_turns=tuple(customer_turns), conditions=conditions or {},
    )


def plan_of(seconds: list[float]) -> ReplayPlan:
    """A plan over clips of the given lengths, whose audio is silence (only the lengths matter here)."""
    from app.simulation.replay import ReplayClip

    clips = [ReplayClip(text=f"line {i + 1}", start=10.0 * i, end=10.0 * i + s, pcm=bytes(int(s * RATE) * 2))
             for i, s in enumerate(seconds)]
    return ReplayPlan(clips, gap=GAP, patience=8.0, settle=2.0)


# ── 1. the clips are the original audio ──────────────────────────────────


def test_a_clip_is_loaded_as_the_original_samples(clips_folder: Path) -> None:
    samples = ramp(RATE * 2)
    name = write_clip(clips_folder, "call-1/turn-02-customer.wav", samples)

    [clip] = load_clips(turns_for([name], [9.73]))

    assert clip.pcm == array.array("h", samples).tobytes(), "no gain, filter or resampling on the customer's voice"
    assert (clip.text, clip.start) == ("line 1", 9.73)


def test_a_clip_is_cut_into_20_ms_frames_and_nothing_is_added(clips_folder: Path) -> None:
    samples = ramp(RATE + 100)  # one second and a bit: the last frame is partial
    name = write_clip(clips_folder, "call-1/a.wav", samples)
    [clip] = load_clips(turns_for([name], [0.0]))

    frames = clip_frames(clip)

    assert all(len(f) == FRAME_BYTES for f in frames)
    assert len(frames) == 51
    assert b"".join(frames)[: len(clip.pcm)] == clip.pcm
    assert not any(b"".join(frames)[len(clip.pcm):]), "the padding is silence"


def test_a_clip_that_is_missing_stops_the_replay_and_names_it(clips_folder: Path) -> None:
    with pytest.raises(SimulationError, match="call-1/gone.wav"):
        load_clips(turns_for(["call-1/gone.wav"], [4.0]))


# ── 2. the replay is a replay, not a Gemini call ─────────────────────────


def test_a_strict_case_with_a_missing_clip_fails_on_the_clip_before_any_call_or_gemini(
    clips_folder: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GAF_WS_URL", "ws://127.0.0.1:9/voice/ws")
    monkeypatch.setenv("GAF_TOKEN", "a-token")
    monkeypatch.setenv("GAF_ORG_ID", "20")
    get_settings.cache_clear()

    with pytest.raises(SimulationError) as caught:
        gaf_simulator(
            scenario=strict_scenario(turns_for(["call-1/gone.wav"], [4.0])),
            scenario_id="1", agent_version="build-a", trial=1,
        )

    message = str(caught.value)
    assert "call-1/gone.wav" in message
    assert "GEMINI_API_KEY" not in message, "a replay needs no caller model"
    assert "cannot reach" not in message, "the clips are checked before the agent is called"


def test_a_case_without_clips_is_still_played_by_the_gemini_caller(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GAF_TOKEN", "a-token")
    monkeypatch.setenv("GAF_ORG_ID", "20")
    get_settings.cache_clear()
    scenario = Scenario(
        key="scripted", title="Scripted", persona="A shopper.", goal="Ask about shoes.", user_script=("Hello.",),
        replay_mode="script",
    )

    with pytest.raises(SimulationError, match="GEMINI_API_KEY"):
        gaf_simulator(scenario=scenario, scenario_id="1", agent_version="build-a", trial=1)


def test_line_conditions_apply_to_the_replayed_voice(clips_folder: Path) -> None:
    name = write_clip(clips_folder, "call-1/a.wav", ramp(RATE * 3))
    [clip] = load_clips(turns_for([name], [0.0]))
    frames = clip_frames(clip)

    clean = plan_for(strict_scenario(turns_for([name], [0.0])), "build-a", 1).to_agent
    noisy = plan_for(strict_scenario(turns_for([name], [0.0]), {"noise": 3}), "build-a", 1).to_agent

    assert [out for f in frames for out in clean.push(f)] == frames, "no conditions: the clip is untouched"
    assert [out for f in frames for out in noisy.push(f)] != frames
    assert quiet_floor(run(LineConditions(noise=3), frames)) > 0, "the same noise the live calls get"


# ── 3. when each clip starts: after the agent, not on the original clock ─


def test_the_first_clip_waits_for_the_agents_greeting_to_finish_and_the_gap() -> None:
    plan = plan_of([2.7, 2.0])

    assert plan.next_due(now=1.0, agent_turn=-1, agent_play_end=0.0) is None, "the agent has not greeted yet"
    assert plan.next_due(now=4.0, agent_turn=0, agent_play_end=5.0) is None, "the greeting is still playing"
    assert plan.next_due(now=5.0 + GAP - 0.01, agent_turn=0, agent_play_end=5.0) is None, "the gap has not passed"
    assert plan.next_due(now=5.0 + GAP + 0.01, agent_turn=0, agent_play_end=5.0) == 0


def test_the_first_clip_starts_anyway_when_the_agent_never_greets() -> None:
    plan = plan_of([2.7])

    assert plan.next_due(now=7.9, agent_turn=-1, agent_play_end=0.0) is None
    assert plan.next_due(now=8.1, agent_turn=-1, agent_play_end=0.0) == 0


def test_the_next_clip_waits_for_the_agents_reply_to_start_and_end_then_the_gap() -> None:
    plan = plan_of([2.7, 2.0])
    plan.started(0, now=6.0)  # the first clip plays from 6.0 to 8.7; the agent's greeting was turn 0

    assert plan.next_due(now=9.0, agent_turn=0, agent_play_end=5.0) is None, "the agent has not replied yet"
    assert plan.next_due(now=11.0, agent_turn=1, agent_play_end=12.0) is None, "the reply is still playing"
    assert plan.next_due(now=12.0 + GAP - 0.01, agent_turn=1, agent_play_end=12.0) is None
    assert plan.next_due(now=12.0 + GAP + 0.01, agent_turn=1, agent_play_end=12.0) == 1


def test_a_clip_never_starts_over_the_previous_one() -> None:
    plan = plan_of([4.0, 2.0])
    plan.started(0, now=6.0)  # plays until 10.0

    assert plan.next_due(now=8.0, agent_turn=1, agent_play_end=7.0) is None, "the agent answered early; the clip runs"
    assert plan.next_due(now=10.0 + GAP + 0.01, agent_turn=1, agent_play_end=7.0) == 1


def test_the_next_clip_starts_after_the_patience_when_the_agent_says_nothing() -> None:
    plan = plan_of([2.0, 2.0])
    plan.started(0, now=6.0)  # ends at 8.0

    assert plan.next_due(now=8.0 + 7.9, agent_turn=0, agent_play_end=5.0) is None
    assert plan.next_due(now=8.0 + 8.1, agent_turn=0, agent_play_end=5.0) == 1


def test_each_clip_is_played_once_in_its_original_order() -> None:
    plan = plan_of([1.0, 1.0, 1.0])
    order = []
    now, turn, end = 5.5, 0, 5.0
    for _ in range(3):
        index = plan.next_due(now=now, agent_turn=turn, agent_play_end=end)
        assert index is not None
        order.append(index)
        plan.started(index, now=now)
        turn, end = turn + 1, now + 4.0  # the agent replies after the clip
        now = end + GAP + 0.1

    assert order == [0, 1, 2]
    assert plan.next_due(now=now + 60, agent_turn=turn, agent_play_end=end) is None, "nothing is left to play"


def test_the_replay_is_finished_after_the_last_reply_and_the_settle_time() -> None:
    plan = plan_of([1.0, 1.0])
    plan.started(0, now=6.0)
    plan.started(1, now=14.0)  # the last clip ends at 15.0

    assert plan.finished(now=15.5, agent_turn=1, agent_play_end=12.0) is False, "the agent has not answered it yet"
    assert plan.finished(now=20.0, agent_turn=2, agent_play_end=21.0) is False, "the reply is still playing"
    assert plan.finished(now=21.0 + 1.9, agent_turn=2, agent_play_end=21.0) is False, "settle time not over"
    assert plan.finished(now=21.0 + 2.1, agent_turn=2, agent_play_end=21.0) is True


def test_the_replay_is_finished_after_the_patience_when_the_last_clip_gets_no_answer() -> None:
    plan = plan_of([1.0])
    plan.started(0, now=6.0)  # ends at 7.0

    assert plan.finished(now=7.0 + 7.9, agent_turn=0, agent_play_end=5.0) is False
    assert plan.finished(now=7.0 + 8.1, agent_turn=0, agent_play_end=5.0) is True


# ── 4. live: a real call's customer, replayed to the real agent ──────────


def real_case(db: Session, key: str, names: tuple[str, ...]) -> int:
    """A strict case over some of a real call's customer clips, as promotion stores them."""
    turns = [
        {"text": f"original line {i + 1}", "start": 9.0 + 7.0 * i, "end": 12.0 + 7.0 * i,
         "clip": f"{REAL_CALL}/{name}", "suspect": False}
        for i, name in enumerate(names)
    ]
    row = SimulationScenario(
        organization_id=ORG, key=key, title="Replay of a real call", persona="The caller from a real production call.",
        goal="Get what the caller wanted.", user_script=[t["text"] for t in turns], expected_tool_calls=[],
        forbidden_tool_calls=[], mocked_tools=[], adversarial=False, character="orig", replay_mode="strict",
        customer_turns=turns, source_call_id=REAL_CALL,
    )
    db.add(row)
    db.commit()
    return int(row.id)


@live
@needs_real_clips
def test_the_agent_hears_the_original_customers_voice_and_answers_between_the_clips(
    client: TestClient, db: Session, live_settings: Settings, tmp_path: Path
) -> None:
    from tests.test_line_realism import stereo
    from tests.test_live_simulation_api import channel_levels  # noqa: F401  (shared recording helpers)

    add_rule(db)
    case = real_case(db, "replay_real", REAL_CLIPS)
    started = time.monotonic()

    run_detail, detail = play(client, case)

    assert run_detail["calls"][0]["error"] is None, run_detail["calls"][0]
    assert detail["end_reason"] == "replay_finished", detail["end_reason"]
    assert time.monotonic() - started < 160
    customer = [t for t in detail["turns"] if t["speaker"] == "customer"]
    assert [t["text"] for t in customer] == [f"original line {i + 1}" for i in range(len(REAL_CLIPS))]
    assert any(t["speaker"] == "agent" for t in detail["turns"]), "the agent answered"
    for pause in caller_pauses(detail):
        assert pause >= 0.4, f"a clip started over the agent: {pause}"
    caller, agent = stereo(client, detail["call_id"], tmp_path)
    assert max(abs(v) for v in agent) > 1000, "the agent's real voice is on the right channel"
    assert max(abs(v) for v in caller) > 1000

    # the left channel is the clip itself: align on the first loud sample, then compare two seconds
    from app.simulation.replay import load_clips as load

    [first, *_] = load([{"text": "x", "start": 0, "end": 1, "clip": f"{REAL_CALL}/{REAL_CLIPS[0]}"}])
    original = array.array("h")
    original.frombytes(first.pcm)
    at = next(i for i, v in enumerate(original) if abs(v) > 1000)
    heard_at = next(i for i, v in enumerate(caller) if abs(v) > 1000)
    window = min(RATE * 2, len(original) - at, len(caller) - heard_at)  # two seconds, or what the clip has left
    a = [float(v) for v in original[at:at + window]]
    b = [float(v) for v in caller[heard_at:heard_at + window]]
    assert window > RATE // 2
    from tests.test_line_realism import correlation

    assert correlation(a, b) > 0.99, "what the agent heard is the original voice"
