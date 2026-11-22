# ruff: noqa: F811
"""Caller behaviors on a live call: ``interrupts``, ``silence``, ``fast``, ``slow`` and ``changes``.

A case's ``conditions.behaviors`` shapes how the Gemini caller plays the call against the real agent. Three of the
behaviors are done by the harness, not asked of the model, so they can be measured:
  * ``fast`` / ``slow`` time-stretch the caller's audio (pitch kept) before the agent hears it, 1.3x and 0.75x;
  * ``silence`` holds the caller's first reply for 6 s;
  * ``interrupts`` releases the caller's line while the agent is still speaking, once per call.
``changes`` is a prompt rule: the caller asks for one thing, then corrects themselves once.

Contract these tests set for the new code:
  * ``app.simulation.speed``: ``speed_factor(behaviors) -> float`` (1.3, 0.75 or 1.0) and
    ``SpeedStretcher(factor)`` with ``push(pcm: bytes) -> bytes`` and ``flush() -> bytes`` (PCM16 mono 24 kHz).
  * ``app.simulation.pacing``: ``CallerPacing(gap, behaviors)`` with ``reply_gap() -> float`` (asked once per new
    caller reply) and ``interrupt_now(turn_index, speaking_for) -> bool`` (asked while the agent speaks).
  * ``behaviors`` accepts ``slow``; ``fast`` and ``slow`` together are rejected.
  * ``instructions()`` adds a "change your mind" rule when ``changes`` is set.
  * A call detail has ``agent_interrupts``: how many times the agent reported being interrupted by the caller.

Most tests are offline and free. The live ones (RUN_LIVE=1) spend real money and need the agent on port 8001.
"""

from __future__ import annotations

import array
import math
import os
import struct
from typing import Any

import pytest

from app.simulation.base import Scenario
from app.simulation.characters import character_by_id
from app.simulation.live import instructions
from app.simulation.pacing import CallerPacing
from app.simulation.speed import SpeedStretcher, speed_factor
from tests.conftest import add_rule
from tests.test_live_simulation_api import (  # noqa: F401
    API,
    SHOES_GOAL,
    caller_pauses,
    live_settings,
    play,
    spoken,
)

RATE = 24000
FRAME_BYTES = RATE // 50 * 2
NORMAL_GAP = 1.0
SILENCE_SECONDS = 6.0
INTERRUPT_AFTER = 1.5
CORRECTIONS = ("actually", "wait", "changed my mind", "change my mind", "sorry, i meant", "no, i meant")
# Words per second of the caller's turns. Provisional: set from one real probe call before the live tests are used.
FAST_WPS = 3.2
SLOW_WPS = 2.2

live = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="spends real money; set RUN_LIVE=1 to run")


# ── helpers ──────────────────────────────────────────────────────────────


def tone(hz: float, seconds: float, amplitude: int = 8000) -> bytes:
    count = int(seconds * RATE)
    return struct.pack(f"<{count}h", *(int(amplitude * math.sin(2 * math.pi * hz * n / RATE)) for n in range(count)))


def stretch(pcm: bytes, factor: float, piece: int | None = None) -> bytes:
    stretcher = SpeedStretcher(factor)
    out = bytearray()
    if piece is None:
        out += stretcher.push(pcm)
    else:
        for at in range(0, len(pcm), piece):
            out += stretcher.push(pcm[at:at + piece])
    out += stretcher.flush()
    return bytes(out)


def seconds_of(pcm: bytes) -> float:
    return len(pcm) / 2 / RATE


def frequency(pcm: bytes) -> float:
    """Pitch of a pure tone, from its rising zero crossings."""
    data = array.array("h")
    data.frombytes(pcm)
    crossings = sum(1 for a, b in zip(data, data[1:], strict=False) if a < 0 <= b)
    return crossings / seconds_of(pcm)


def case_payload(key: str, behaviors: list[str]) -> dict[str, Any]:
    return {
        "key": key, "title": key.title(), "persona": "A shopper phoning an online store.", "goal": SHOES_GOAL,
        "user_script": ["Hello, I have a question about a product."], "character": "priya",
        "expected_tool_calls": [{"name": "search_products", "arguments": {}}],
        "conditions": {"behaviors": behaviors},
    }


def scenario(behaviors: list[str]) -> Scenario:
    return Scenario(
        key="shoes", title="Shoes", persona="A shopper phoning an online store.", goal=SHOES_GOAL,
        user_script=("Hello, I have a question about a product.",), conditions={"behaviors": behaviors},
    )


def words_per_second(detail: dict[str, Any]) -> float:
    turns = [t for t in detail["turns"] if t["speaker"] == "customer"]
    words = sum(len(t["text"].split()) for t in turns)
    seconds = sum(t["end"] - t["start"] for t in turns)
    return words / seconds


def play_with(client: Any, db: Any, key: str, behaviors: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    add_rule(db)
    response = client.post(f"{API}/scenarios", json=case_payload(key, behaviors))
    assert response.status_code == 200, response.text
    run, detail = play(client, int(response.json()["id"]))
    assert run["calls"][0]["error"] is None, run["calls"][0]
    assert {t["speaker"] for t in detail["turns"]} == {"agent", "customer"}
    return run, detail


# ── 1. which behaviors a case may carry ──────────────────────────────────


def test_slow_is_an_accepted_behavior_and_is_stored(client: Any, db: Any) -> None:
    response = client.post(f"{API}/scenarios", json=case_payload("slow_one", ["slow"]))

    assert response.status_code == 200, response.text
    assert response.json()["conditions"]["behaviors"] == ["slow"]


def test_fast_and_slow_together_are_rejected_with_a_clear_error(client: Any, db: Any) -> None:
    response = client.post(f"{API}/scenarios", json=case_payload("both_speeds", ["fast", "slow"]))

    assert response.status_code == 422
    assert "fast" in response.text and "slow" in response.text


# ── 2. speed: the caller's audio is stretched, the pitch is kept ─────────


def test_the_speed_factor_follows_the_behaviors() -> None:
    assert speed_factor(("fast",)) == 1.3
    assert speed_factor(("slow",)) == 0.75
    assert speed_factor(()) == 1.0
    assert speed_factor(("interrupts", "changes")) == 1.0


def test_fast_makes_the_audio_shorter_by_the_factor() -> None:
    out = stretch(tone(1000, 4), 1.3)

    assert seconds_of(out) == pytest.approx(4 / 1.3, rel=0.03)


def test_slow_makes_the_audio_longer_by_the_factor() -> None:
    out = stretch(tone(1000, 4), 0.75)

    assert seconds_of(out) == pytest.approx(4 / 0.75, rel=0.03)


@pytest.mark.parametrize("factor", [1.3, 0.75])
def test_the_pitch_stays_where_it_was(factor: float) -> None:
    out = stretch(tone(1000, 4), factor)

    assert frequency(out) == pytest.approx(1000, rel=0.02)


def test_a_factor_of_one_returns_the_audio_byte_for_byte() -> None:
    pcm = tone(500, 2)

    assert stretch(pcm, 1.0) == pcm


@pytest.mark.parametrize("factor", [1.3, 0.75])
def test_feeding_the_audio_in_20_ms_pieces_gives_the_same_length_as_one_block(factor: float) -> None:
    pcm = tone(1000, 4)

    whole, pieces = stretch(pcm, factor), stretch(pcm, factor, piece=FRAME_BYTES)

    assert abs(len(whole) - len(pieces)) <= FRAME_BYTES


# ── 3. silence: the caller holds their first reply ───────────────────────


def test_with_silence_the_first_reply_is_held_six_seconds_and_the_rest_use_the_normal_gap() -> None:
    pacing = CallerPacing(NORMAL_GAP, ("silence",))

    assert [pacing.reply_gap() for _ in range(3)] == [SILENCE_SECONDS, NORMAL_GAP, NORMAL_GAP]


def test_without_silence_every_reply_uses_the_normal_gap() -> None:
    pacing = CallerPacing(NORMAL_GAP, ("changes", "fast"))

    assert [pacing.reply_gap() for _ in range(3)] == [NORMAL_GAP] * 3


# ── 4. interrupts: the caller talks over the agent, once ─────────────────


def test_the_caller_interrupts_once_after_the_agent_has_spoken_a_while() -> None:
    pacing = CallerPacing(NORMAL_GAP, ("interrupts",))

    assert pacing.interrupt_now(1, 0.5) is False
    assert pacing.interrupt_now(1, INTERRUPT_AFTER) is True
    assert pacing.interrupt_now(1, 3.0) is False, "only once per call"
    assert pacing.interrupt_now(2, 3.0) is False


def test_the_caller_never_interrupts_the_greeting() -> None:
    pacing = CallerPacing(NORMAL_GAP, ("interrupts",))

    assert pacing.interrupt_now(0, 5.0) is False
    assert pacing.interrupt_now(1, 5.0) is True


def test_without_interrupts_the_caller_never_talks_over_the_agent() -> None:
    pacing = CallerPacing(NORMAL_GAP, ("silence", "fast"))

    assert all(pacing.interrupt_now(turn, 10.0) is False for turn in range(4))


# ── 5. changes: a prompt rule ────────────────────────────────────────────


def test_changes_adds_the_correction_rule_to_the_callers_instructions() -> None:
    character = character_by_id("priya")

    with_rule = instructions(scenario(["changes"]), character).lower()
    without = instructions(scenario([]), character).lower()

    assert "change your mind" in with_rule
    assert "change your mind" not in without


# ── 6. live: a real call for each behavior (spends real money; RUN_LIVE=1) ──


@live
def test_the_caller_talks_over_the_agent_and_the_agent_notices(
    client: Any, db: Any, live_settings: Any
) -> None:
    _, detail = play_with(client, db, "shoes_interrupts", ["interrupts"])

    turns = detail["turns"]
    overlaps = [
        turns[i - 1]["end"] - turns[i]["start"]
        for i in range(1, len(turns))
        if turns[i]["speaker"] == "customer" and turns[i - 1]["speaker"] == "agent"
    ]
    assert any(overlap >= 0.3 for overlap in overlaps), overlaps
    assert detail["agent_interrupts"] >= 1


@live
def test_the_caller_goes_quiet_for_five_seconds_and_the_agent_still_answers(
    client: Any, db: Any, live_settings: Any
) -> None:
    _, detail = play_with(client, db, "shoes_silence", ["silence"])

    assert max(caller_pauses(detail)) >= 5.0, caller_pauses(detail)
    assert detail["turns"][-1]["speaker"] in {"agent", "customer"}
    assert [t for t in detail["turns"] if t["speaker"] == "agent"][1:], "the agent answered after the silence"


@live
def test_the_caller_changes_their_mind(client: Any, db: Any, live_settings: Any) -> None:
    _, detail = play_with(client, db, "shoes_changes", ["changes"])

    later = " ".join(t["text"] for t in detail["turns"] if t["speaker"] == "customer")
    assert any(phrase in later.lower() for phrase in CORRECTIONS), spoken(detail, "customer")


@live
def test_a_fast_caller_speaks_faster_than_the_threshold(client: Any, db: Any, live_settings: Any) -> None:
    _, detail = play_with(client, db, "shoes_fast", ["fast"])

    assert words_per_second(detail) >= FAST_WPS, words_per_second(detail)


@live
def test_a_slow_caller_speaks_slower_than_the_threshold(client: Any, db: Any, live_settings: Any) -> None:
    _, detail = play_with(client, db, "shoes_slow_speaker", ["slow"])

    assert words_per_second(detail) <= SLOW_WPS, words_per_second(detail)
