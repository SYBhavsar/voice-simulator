"""Step 5 (second half) of test automation: strict replay of a recorded call.

Promoting a call also takes the timed turns the speech-to-text finds in its recording and keeps when the
customer started and stopped speaking. A strict case then replays the customer on exactly that timing, while
the new agent answers relative to when the customer actually finished. Wherever the agent is still talking
when the customer starts, or has not answered by the time the customer speaks again, the call flags a
divergence. A case whose recording gives no usable timing can only be replayed from its script.

The recording holds the audio of the call, not separate caller audio, so what is replayed is the customer's
timing; the generated audio is still tones.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.asr import factory as asr_factory
from app.asr.base import AsrError
from app.config import Settings
from app.conversation import Speaker, Turn
from app.simulation import factory
from app.simulation.base import Scenario, SimulationOutput
from app.simulation.mock import render_call
from tests.conftest import add_rule
from tests.test_promote_call_api import add_evaluated, promote

API = "/api/v1/simulations"

# What the evaluator stores for the call: two customer turns, in order.
STORED: list[dict[str, Any]] = [
    {"turn": 1, "role": "bot", "content": "Hello, how can I help?"},
    {"turn": 2, "role": "user", "content": "I need 151 back for my order."},
    {"turn": 3, "role": "bot", "content": "Done, refunded."},
    {"turn": 4, "role": "user", "content": "Great, thanks."},
]
# When the customer's first turn started and ended in the original call: after the stand-in agent's greeting
# (11 words, 3.85 s) is over, so that turn does not clash with it.
FIRST = (4.5, 6.5)


def timed(customer: list[tuple[float, float]]) -> Any:
    """A stand-in speech-to-text that hears the agent between the given customer turns."""
    def asr(*, file_path: str, call_id: str) -> tuple[Turn, ...]:
        turns = [Turn(1, Speaker.AGENT, "Hello, how can I help?", 0.0, 0.9)]
        for number, (start, end) in enumerate(customer):
            turns.append(Turn(len(turns) + 1, Speaker.CUSTOMER, f"customer turn {number + 1}", start, end))
            turns.append(Turn(len(turns) + 1, Speaker.AGENT, "Done.", end + 0.4, end + 0.9))
        return tuple(turns)
    return asr


def hear(monkeypatch: pytest.MonkeyPatch, customer: list[tuple[float, float]]) -> None:
    monkeypatch.setitem(asr_factory._PROVIDERS, "mock", timed(customer))


def stand_in_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """An agent that answers 0.55 s after the customer stops, in a one-word (0.35 s) reply."""
    def simulator(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
        return render_call(scenario, scenario_id, agent_version, [], b"\x01" * 32, 0.5)

    monkeypatch.setitem(factory._SIMULATORS, "mock", simulator)


def strict_case(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch,
    second: tuple[float, float],
) -> dict[str, Any]:
    hear(monkeypatch, [FIRST, second])
    add_evaluated(db, settings, "real-1", transcript=STORED)
    case: dict[str, Any] = promote(client, "real-1").json()["scenario"]
    return case


def play(client: TestClient, case: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [case["id"]]})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = client.get(f"{API}/calls/sim-{response.json()['run_id']}-{case['key']}-1").json()
    return body


def caller_turns(detail: dict[str, Any]) -> list[tuple[float, float]]:
    return [(t["start"], t["end"]) for t in detail["turns"] if t["speaker"] == "customer"]


def edit(client: TestClient, case_id: int, **body: Any) -> Any:
    return client.patch(f"{API}/scenarios/{case_id}", json=body)


# ── what promotion keeps ─────────────────────────────────────────────────


def test_promotion_keeps_when_the_customer_spoke_in_the_recording(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = strict_case(client, db, settings, monkeypatch, second=(8.0, 9.5))

    assert case["replay_mode"] == "strict"
    assert case["customer_turns"] == [
        {"text": "I need 151 back for my order.", "start": 4.5, "end": 6.5, "clip": None, "suspect": False},
        {"text": "Great, thanks.", "start": 8.0, "end": 9.5, "clip": None, "suspect": False},
    ]


def test_a_recording_without_usable_timing_promotes_as_script_replay_and_says_so(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    hear(monkeypatch, [FIRST])  # one customer turn heard, two in the transcript: they cannot be matched
    add_evaluated(db, settings, "real-1", transcript=STORED)

    response = promote(client, "real-1")

    assert response.status_code == 200
    case = response.json()["scenario"]
    assert case["replay_mode"] == "script" and case["customer_turns"] == []
    assert "timing" in response.json()["replay_note"]
    assert case["user_script"] == ["I need 151 back for my order.", "Great, thanks."]


def test_a_recording_the_speech_to_text_cannot_read_promotes_as_script_replay(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*, file_path: str, call_id: str) -> tuple[Turn, ...]:
        raise AsrError("no speech")

    monkeypatch.setitem(asr_factory._PROVIDERS, "mock", broken)
    add_evaluated(db, settings, "real-1", transcript=STORED)

    response = promote(client, "real-1")

    assert response.status_code == 200
    assert response.json()["scenario"]["replay_mode"] == "script"
    assert response.json()["replay_note"]


def test_a_case_without_timing_cannot_be_switched_to_strict(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    hear(monkeypatch, [FIRST])
    add_evaluated(db, settings, "real-1", transcript=STORED)
    case_id = promote(client, "real-1").json()["scenario"]["id"]

    assert edit(client, case_id, replay_mode="strict").status_code == 422


# ── the replayed call ────────────────────────────────────────────────────


def test_a_strict_call_has_the_customer_on_their_original_timing_whatever_the_character_or_line(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    stand_in_agent(monkeypatch)
    case = strict_case(client, db, settings, monkeypatch, second=(8.0, 9.5))
    edit(client, case["id"], character="dev", conditions={
        "noise": 2, "second_speaker": 0, "codec": 1, "latency": 2, "jitter": 1, "behaviors": ["silence", "fast"],
    })

    detail = play(client, case)

    assert caller_turns(detail) == [(4.5, 6.5), (8.0, 9.5)]
    assert [t["text"] for t in detail["turns"] if t["speaker"] == "customer"] == [
        "I need 151 back for my order.", "Great, thanks.",
    ]
    assert detail["replay_mode"] == "strict"


def test_the_same_case_in_script_mode_is_paced_by_the_simulator(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    stand_in_agent(monkeypatch)
    case = strict_case(client, db, settings, monkeypatch, second=(8.0, 9.5))
    edit(client, case["id"], replay_mode="script")

    detail = play(client, case)

    assert caller_turns(detail) != [(4.5, 6.5), (8.0, 9.5)]
    assert detail["divergences"] == []
    assert detail["replay_mode"] == "script"


# ── divergence ───────────────────────────────────────────────────────────


def test_an_agent_still_talking_when_the_customer_starts_is_flagged(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    stand_in_agent(monkeypatch)
    # The agent answers 0.55 s after 6.5, so from 7.05 to 7.4; the customer starts again at 7.2.
    case = strict_case(client, db, settings, monkeypatch, second=(7.2, 8.5))

    detail = play(client, case)

    flagged = [(d["turn"], d["kind"]) for d in detail["divergences"]]
    second_customer_turn = next(t["index"] for t in detail["turns"] if t["speaker"] == "customer" and t["start"] == 7.2)
    assert flagged == [(second_customer_turn, "talk_over")]
    assert detail["divergences"][0]["at"] == 7.2 and detail["divergences"][0]["message"]


def test_an_agent_that_has_not_answered_when_the_customer_speaks_again_is_flagged(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    stand_in_agent(monkeypatch)
    # The agent would start answering at 7.05, but the customer is already speaking again at 6.8.
    case = strict_case(client, db, settings, monkeypatch, second=(6.8, 8.0))

    detail = play(client, case)

    assert [d["kind"] for d in detail["divergences"]] == ["late_reply"]
    assert detail["divergences"][0]["at"] == 6.8


def test_a_replay_where_the_agent_never_clashes_with_the_customer_has_no_divergences(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    stand_in_agent(monkeypatch)
    case = strict_case(client, db, settings, monkeypatch, second=(9.0, 10.0))

    detail = play(client, case)

    assert detail["divergences"] == []


def test_replaying_a_case_leaves_the_source_call_unchanged(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select

    from app.models import VoiceEval

    add_rule(db, provider="mock")
    stand_in_agent(monkeypatch)
    case = strict_case(client, db, settings, monkeypatch, second=(7.2, 8.5))
    before = db.scalars(select(VoiceEval.transcript).where(VoiceEval.call_id == "real-1")).all()

    play(client, case)
    db.expire_all()

    assert db.scalars(select(VoiceEval.transcript).where(VoiceEval.call_id == "real-1")).all() == before
    assert client.get("/api/v1/voice-evals/real-1").status_code == 200
