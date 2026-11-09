"""Step 5 (first half) of test automation: voice characters and the replay mode on a case.

A case names the character who plays the customer (one of six fixed ones) and, when it came from a recording,
how the recording is replayed: ``strict`` (the original audio) or ``script`` (the simulator re-says the turns).
The mock simulator changes pace and pauses with the character. Playing the original audio and flagging where
the agent diverged is not part of this step.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.asr import factory as asr_factory
from app.config import Settings
from app.conversation import Speaker, Turn
from tests.conftest import add_rule
from tests.test_promote_call_api import add_evaluated, promote

API = "/api/v1/simulations"


@pytest.fixture(autouse=True)
def recording_heard_with_both_customer_turns(monkeypatch: pytest.MonkeyPatch) -> None:
    """The promoted calls here have two customer turns; this speech-to-text hears both, so they replay strictly."""
    def asr(*, file_path: str, call_id: str) -> tuple[Turn, ...]:
        return (
            Turn(1, Speaker.AGENT, "Hello", 0.0, 1.0), Turn(2, Speaker.CUSTOMER, "one", 2.0, 3.0),
            Turn(3, Speaker.AGENT, "Done", 3.5, 4.0), Turn(4, Speaker.CUSTOMER, "two", 5.0, 6.0),
        )

    monkeypatch.setitem(asr_factory._PROVIDERS, "mock", asr)
CHARACTER_IDS = ["orig", "priya", "marcus", "anjali", "dev", "rosa"]


# ── helpers ──────────────────────────────────────────────────────────────


def make_scenario(client: TestClient, key: str = "reschedule", **extra: Any) -> Any:
    return client.post(f"{API}/scenarios", json={
        "key": key, "title": key.title(), "persona": "A caller.", "goal": "Get it done.",
        "user_script": ["First request.", "Second request.", "Third request."],
        "expected_tool_calls": [{"name": "book_slot", "arguments": {}}], **extra,
    })


def edit(client: TestClient, scenario_id: int, **body: Any) -> Any:
    return client.patch(f"{API}/scenarios/{scenario_id}", json=body)


def run_call(client: TestClient, scenario_id: int, key: str) -> dict[str, Any]:
    response = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [scenario_id]})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = client.get(f"{API}/calls/sim-{response.json()['run_id']}-{key}-1").json()
    return body


def caller_pauses(detail: dict[str, Any]) -> list[float]:
    """How long the caller waited before each of their turns."""
    turns = detail["turns"]
    return [round(turns[i]["start"] - turns[i - 1]["end"], 2) for i in range(1, len(turns)) if turns[i]["speaker"] == "customer"]


def promoted_case(client: TestClient, db: Session, settings: Settings) -> dict[str, Any]:
    add_evaluated(db, settings, "real-1")
    scenario: dict[str, Any] = promote(client, "real-1").json()["scenario"]
    return scenario


# ── the library ──────────────────────────────────────────────────────────


def test_the_library_lists_the_six_characters_with_a_name_and_description(client: TestClient) -> None:
    response = client.get(f"{API}/characters")

    assert response.status_code == 200
    characters = response.json()["characters"]
    assert [c["id"] for c in characters] == CHARACTER_IDS
    assert all(c["name"] and c["description"] for c in characters)
    assert next(c for c in characters if c["id"] == "orig")["name"] == "Original voice"
    assert next(c for c in characters if c["id"] == "priya")["description"] == "Brisk, impatient"


# ── choosing a character ─────────────────────────────────────────────────


def test_a_scenario_without_a_character_gets_priya_and_no_replay_mode(client: TestClient) -> None:
    response = make_scenario(client)

    assert response.status_code == 200
    assert response.json()["character"] == "priya"
    assert response.json()["replay_mode"] is None


def test_a_scenario_keeps_the_character_it_was_created_with(client: TestClient) -> None:
    response = make_scenario(client, character="marcus")

    assert response.json()["character"] == "marcus"
    listed = client.get(f"{API}/scenarios").json()["scenarios"]
    assert next(s for s in listed if s["key"] == "reschedule")["character"] == "marcus"


def test_an_unknown_character_is_rejected_on_create_and_edit(client: TestClient) -> None:
    created = make_scenario(client, key="first", character="batman")
    scenario_id = make_scenario(client, key="second").json()["id"]

    assert created.status_code == 422
    assert edit(client, scenario_id, character="batman").status_code == 422
    assert client.get(f"{API}/scenarios").json()["scenarios"][-1]["character"] == "priya"


def test_editing_the_character_changes_nothing_else(client: TestClient) -> None:
    scenario_id = make_scenario(
        client, character="priya", mocked_tools=[{"name": "book_slot", "response": {"id": 1}}],
    ).json()["id"]
    before = next(s for s in client.get(f"{API}/scenarios").json()["scenarios"] if s["id"] == scenario_id)

    response = edit(client, scenario_id, character="dev")

    assert response.status_code == 200
    assert response.json()["character"] == "dev"
    assert {**response.json(), "character": "priya"} == before


# ── what the call shows ──────────────────────────────────────────────────


def test_a_call_reports_the_character_of_its_scenario(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, character="anjali").json()["id"]

    detail = run_call(client, scenario_id, "reschedule")

    assert detail["character"] == "anjali"
    assert detail["replay_mode"] is None


def test_different_characters_pace_the_same_call_differently(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, character="priya").json()["id"]
    brisk = run_call(client, scenario_id, "reschedule")

    edit(client, scenario_id, character="dev")
    slow = run_call(client, scenario_id, "reschedule")

    assert [t["text"] for t in slow["turns"]] == [t["text"] for t in brisk["turns"]]
    assert min(caller_pauses(slow)) > max(caller_pauses(brisk))
    assert slow["turns"][-1]["end"] > brisk["turns"][-1]["end"]


def test_the_same_character_gives_the_same_call_every_time(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, character="rosa").json()["id"]

    first = run_call(client, scenario_id, "reschedule")
    second = run_call(client, scenario_id, "reschedule")

    assert first["turns"] == second["turns"]


# ── replay mode ──────────────────────────────────────────────────────────


def test_a_promoted_call_starts_with_the_original_voice_and_strict_replay(
    client: TestClient, db: Session, settings: Settings
) -> None:
    case = promoted_case(client, db, settings)

    assert case["character"] == "orig"
    assert case["replay_mode"] == "strict"
    assert case["source_call_id"] == "real-1"


def test_a_recorded_case_can_switch_between_strict_and_script_replay(
    client: TestClient, db: Session, settings: Settings
) -> None:
    case = promoted_case(client, db, settings)

    to_script = edit(client, case["id"], replay_mode="script")
    back = edit(client, case["id"], replay_mode="strict")

    assert to_script.status_code == 200 and to_script.json()["replay_mode"] == "script"
    assert back.status_code == 200 and back.json()["replay_mode"] == "strict"


def test_a_call_reports_the_replay_mode_of_its_case(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_rule(db, provider="mock")
    case = promoted_case(client, db, settings)
    edit(client, case["id"], replay_mode="script")

    detail = run_call(client, case["id"], case["key"])

    assert detail["replay_mode"] == "script"
    assert detail["character"] == "orig"


def test_strict_replay_needs_a_recording(client: TestClient) -> None:
    created = make_scenario(client, key="typed", replay_mode="strict")
    scenario_id = make_scenario(client, key="typed_two").json()["id"]

    assert created.status_code == 422
    assert edit(client, scenario_id, replay_mode="strict").status_code == 422
    assert edit(client, scenario_id, replay_mode="script").status_code == 422
    assert client.get(f"{API}/scenarios").json()["scenarios"][-1]["replay_mode"] is None


def test_an_unknown_replay_mode_is_rejected(client: TestClient, db: Session, settings: Settings) -> None:
    case = promoted_case(client, db, settings)

    assert edit(client, case["id"], replay_mode="rewind").status_code == 422
