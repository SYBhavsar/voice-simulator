"""Editing a scenario's conditions and mocked tools: ``PATCH /scenarios/{id}``.

Only those two fields can be edited (the script, goal, tool expectations and key stay as created), and only
the fields sent change. Calls that already ran keep the conditions they ran with.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import VoiceEval
from app.simulation import factory
from app.simulation.base import Scenario, SimulationOutput
from app.simulation.mock import render_call
from tests.conftest import ORG, add_call, add_rule

API = "/api/v1/simulations"
CLEAN = {"noise": 0, "second_speaker": 0, "codec": 0, "latency": 0, "jitter": 0, "behaviors": [], "ambient": None, "both_ways": False, "accent": None}
BOOK = {"name": "book_slot", "response": {"booking_id": "BK-1"}}


# ── helpers ──────────────────────────────────────────────────────────────


def make_scenario(client: TestClient, key: str = "reschedule", **extra: Any) -> int:
    response = client.post(f"{API}/scenarios", json={
        "key": key, "title": key.title(), "persona": "A caller.", "goal": "Get it done.",
        "user_script": ["First request.", "Second request."],
        "expected_tool_calls": [{"name": "book_slot", "arguments": {}}], **extra,
    })
    assert response.status_code == 200, response.text
    scenario_id: int = response.json()["id"]
    return scenario_id


def edit(client: TestClient, scenario_id: int, **body: Any) -> Any:
    return client.patch(f"{API}/scenarios/{scenario_id}", json=body)


def listed(client: TestClient, scenario_id: int) -> dict[str, Any]:
    scenarios = client.get(f"{API}/scenarios").json()["scenarios"]
    found: dict[str, Any] = next(s for s in scenarios if s["id"] == scenario_id)
    return found


def stand_in_agent(plan: list[tuple[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch) -> None:
    def simulator(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
        return render_call(scenario, scenario_id, agent_version, plan, b"\x01" * 32, 0.5)

    monkeypatch.setitem(factory._SIMULATORS, "mock", simulator)


def run_call(client: TestClient, scenario_id: int, key: str) -> dict[str, Any]:
    response = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [scenario_id]})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = client.get(f"{API}/calls/sim-{response.json()['run_id']}-{key}-1").json()
    return body


# ── what can be edited ───────────────────────────────────────────────────


def test_patching_conditions_updates_the_scenario(client: TestClient) -> None:
    scenario_id = make_scenario(client)

    response = edit(client, scenario_id, conditions={**CLEAN, "noise": 2, "behaviors": ["silence"]})

    assert response.status_code == 200
    expected = {**CLEAN, "noise": 2, "behaviors": ["silence"]}
    assert response.json()["conditions"] == expected
    assert listed(client, scenario_id)["conditions"] == expected


def test_patching_mocked_tools_replaces_the_whole_list(client: TestClient) -> None:
    scenario_id = make_scenario(client, mocked_tools=[BOOK])

    response = edit(client, scenario_id, mocked_tools=[{"name": "cancel_slot", "response": {}}])

    assert response.status_code == 200
    assert listed(client, scenario_id)["mocked_tools"] == [{"name": "cancel_slot", "response": {}}]


def test_only_the_fields_sent_change(client: TestClient) -> None:
    scenario_id = make_scenario(client, mocked_tools=[BOOK], conditions={**CLEAN, "latency": 1})

    edit(client, scenario_id, conditions={**CLEAN, "noise": 3})
    after_conditions = listed(client, scenario_id)
    edit(client, scenario_id, mocked_tools=[])
    after_mocks = listed(client, scenario_id)

    assert after_conditions["mocked_tools"] == [BOOK]
    assert after_mocks["conditions"] == {**CLEAN, "noise": 3}
    assert (after_mocks["title"], after_mocks["user_script"], after_mocks["key"]) == (
        "Reschedule", ["First request.", "Second request."], "reschedule",
    )


# ── what is rejected ─────────────────────────────────────────────────────


@pytest.mark.parametrize("bad", [
    {"conditions": {**CLEAN, "noise": 4}},
    {"conditions": {**CLEAN, "behaviors": ["dances"]}},
    {"mocked_tools": [{"name": "Book Slot!", "response": {}}]},
])
def test_invalid_values_are_rejected_and_change_nothing(client: TestClient, bad: dict[str, Any]) -> None:
    scenario_id = make_scenario(client, mocked_tools=[BOOK])
    before = listed(client, scenario_id)

    response = edit(client, scenario_id, **bad)

    assert response.status_code == 422
    assert listed(client, scenario_id) == before


def test_an_empty_body_is_rejected(client: TestClient) -> None:
    scenario_id = make_scenario(client)

    assert edit(client, scenario_id).status_code == 422


def test_an_unknown_scenario_is_not_found(client: TestClient) -> None:
    assert edit(client, 9999, conditions=CLEAN).status_code == 404


def test_the_other_fields_cannot_be_edited(client: TestClient) -> None:
    scenario_id = make_scenario(client)

    assert edit(client, scenario_id, title="Renamed").status_code == 422
    assert edit(client, scenario_id, adversarial=True).status_code == 422
    assert listed(client, scenario_id)["title"] == "Reschedule"


# ── effect on runs ───────────────────────────────────────────────────────


def test_calls_that_already_ran_keep_the_conditions_they_ran_with(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    stand_in_agent([("book_slot", {})], monkeypatch)
    scenario_id = make_scenario(client, conditions={**CLEAN, "latency": 1})
    first = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [scenario_id]})
    first_id = first.json()["run_id"]

    edit(client, scenario_id, conditions={**CLEAN, "latency": 3})

    old = client.get(f"{API}/calls/sim-{first_id}-reschedule-1").json()
    assert old["conditions"]["latency"] == 1


def test_the_next_run_uses_the_new_conditions_and_mocks(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    stand_in_agent([("book_slot", {}), ("cancel_slot", {})], monkeypatch)
    scenario_id = make_scenario(
        client, mocked_tools=[BOOK, {"name": "cancel_slot", "response": {}}], conditions={**CLEAN, "latency": 1},
    )
    assert run_call(client, scenario_id, "reschedule")["status"] != "errored"

    edit(client, scenario_id, conditions={**CLEAN, "latency": 3}, mocked_tools=[BOOK])
    detail = run_call(client, scenario_id, "reschedule")

    assert detail["status"] == "errored"  # cancel_slot is no longer mocked, so it is blocked
    assert "cancel_slot" in detail["error"]
    assert detail["conditions"]["latency"] == 3


def test_a_promoted_case_can_be_edited_and_keeps_its_source_link(
    client: TestClient, db: Session, settings: Settings
) -> None:
    from datetime import UTC, datetime

    add_call(db, settings, "real-1")
    now = datetime.now(UTC)
    db.add(VoiceEval(
        organization_id=ORG, call_id="real-1", channel="plivo", passed=False,
        transcript=[{"speaker": "customer", "text": "I need a refund."}], turn_count=1,
        judge_verdict={"pass": False, "errors": []}, created_at=now, updated_at=now,
    ))
    db.commit()
    case_id = client.post("/api/v1/voice-evals/calls/real-1/promote").json()["scenario"]["id"]

    response = edit(client, case_id, conditions={**CLEAN, "noise": 1})

    assert response.status_code == 200
    assert response.json()["conditions"]["noise"] == 1
    assert response.json()["source_call_id"] == "real-1"
