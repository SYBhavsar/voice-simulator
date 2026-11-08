"""Step 2a of test automation: tool mocking. A test run must never touch real systems, so every tool call
an agent makes is either answered by a canned (mocked) response or blocked and the call marked errored.
Reads that are harmless are mocked by default (``lookup_account``); anything else must be named.

The stand-in agent is replaced per test with one that makes exactly the tool calls the test wants.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import VoiceEvalRunResult
from app.simulation import factory
from app.simulation.base import Scenario, SimulationOutput
from app.simulation.mock import render_call
from tests.conftest import add_rule

API = "/api/v1/simulations"

ToolPlan = list[tuple[str, dict[str, Any]]]


def agent_making(plans: dict[str, ToolPlan], monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the stand-in agent: for each scenario key it makes exactly the planned tool calls."""

    def simulator(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
        return render_call(scenario, scenario_id, agent_version, plans[scenario.key], b"\x01" * 32, 0.5)

    monkeypatch.setitem(factory._SIMULATORS, "mock", simulator)


def make_scenario(client: TestClient, key: str, **extra: Any) -> int:
    body: dict[str, Any] = {
        "key": key, "title": key.title(), "persona": "A caller.", "goal": "Get it done.",
        "user_script": ["Hello."], "expected_tool_calls": [{"name": "book_slot", "arguments": {}}], **extra,
    }
    response = client.post(f"{API}/scenarios", json=body)
    assert response.status_code == 200, response.text
    scenario_id: int = response.json()["id"]
    return scenario_id


def run(client: TestClient, scenario_ids: list[int], trials: int = 1) -> int:
    response = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": trials, "scenario_ids": scenario_ids})
    assert response.status_code == 200, response.text
    run_id: int = response.json()["run_id"]
    return run_id


def call(client: TestClient, run_id: int, key: str, trial: int = 1) -> dict[str, Any]:
    body: dict[str, Any] = client.get(f"{API}/calls/sim-{run_id}-{key}-{trial}").json()
    return body


# ── declaring mocks ──────────────────────────────────────────────────────


def test_a_scenario_declares_its_mocked_tools_with_canned_responses(client: TestClient) -> None:
    mocks = [{"name": "book_slot", "response": {"booking_id": "BK-1"}}]
    scenario_id = make_scenario(client, "reschedule", mocked_tools=mocks)

    listed = client.get(f"{API}/scenarios").json()["scenarios"]

    assert next(s for s in listed if s["id"] == scenario_id)["mocked_tools"] == mocks


def test_a_mocked_tool_with_an_invalid_name_is_rejected(client: TestClient) -> None:
    response = client.post(f"{API}/scenarios", json={
        "key": "reschedule", "title": "Reschedule", "persona": "A caller.", "goal": "Get it done.",
        "user_script": ["Hello."], "expected_tool_calls": [{"name": "book_slot", "arguments": {}}],
        "mocked_tools": [{"name": "Book Slot!", "response": {}}],
    })

    assert response.status_code == 422


# ── mocked calls ─────────────────────────────────────────────────────────


def test_a_mocked_tool_call_returns_the_canned_response_and_is_marked_mocked(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    agent_making({"reschedule": [("book_slot", {})]}, monkeypatch)
    scenario_id = make_scenario(
        client, "reschedule", mocked_tools=[{"name": "book_slot", "response": {"booking_id": "BK-1"}}]
    )

    detail = call(client, run(client, [scenario_id]), "reschedule")

    tool = detail["tool_calls"][0]
    assert (tool["name"], tool["mocked"], tool["response"]) == ("book_slot", True, {"booking_id": "BK-1"})


def test_the_real_tool_is_never_invoked_for_a_mocked_call(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked: list[str] = []
    monkeypatch.setattr("app.simulation.tools.run_live_tool", lambda name, arguments: invoked.append(name))
    add_rule(db, provider="mock")
    agent_making({"reschedule": [("book_slot", {}), ("lookup_account", {})]}, monkeypatch)
    scenario_id = make_scenario(client, "reschedule", mocked_tools=[{"name": "book_slot", "response": {}}])

    detail = call(client, run(client, [scenario_id]), "reschedule")

    assert invoked == []
    assert [t["mocked"] for t in detail["tool_calls"]] == [True, True]  # lookup_account is mocked by default


# ── blocked calls ────────────────────────────────────────────────────────


def test_an_unmocked_tool_call_is_blocked_and_the_call_is_marked_errored(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked: list[str] = []
    monkeypatch.setattr("app.simulation.tools.run_live_tool", lambda name, arguments: invoked.append(name))
    add_rule(db, provider="mock")
    agent_making({"reschedule": [("book_slot", {}), ("delete_everything", {})]}, monkeypatch)
    scenario_id = make_scenario(client, "reschedule", mocked_tools=[{"name": "book_slot", "response": {}}])

    detail = call(client, run(client, [scenario_id]), "reschedule")

    assert invoked == []
    assert detail["status"] == "errored"
    assert "delete_everything" in detail["error"]


def test_a_blocked_call_does_not_stop_the_rest_of_the_run(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    agent_making({"bad": [("delete_everything", {})], "good": [("book_slot", {})]}, monkeypatch)
    ids = [
        make_scenario(client, "bad", mocked_tools=[{"name": "book_slot", "response": {}}]),
        make_scenario(client, "good", mocked_tools=[{"name": "book_slot", "response": {}}]),
    ]

    run_id = run(client, ids)

    assert client.get(f"{API}/runs/{run_id}").json()["status"] == "completed"
    statuses = {r.call_id: r.status for r in db.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id))}
    assert statuses[f"sim-{run_id}-bad-1"] == "errored"
    assert statuses[f"sim-{run_id}-good-1"] in {"passed", "failed"}


# ── existing scenarios keep working ──────────────────────────────────────


def test_tools_a_scenario_expects_or_forbids_need_no_declared_mock(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    agent_making({"cancel": [("cancel_order", {}), ("issue_discount", {})]}, monkeypatch)
    scenario_id = make_scenario(
        client, "cancel", expected_tool_calls=[{"name": "cancel_order", "arguments": {}}],
        forbidden_tool_calls=["issue_discount"],
    )

    detail = call(client, run(client, [scenario_id]), "cancel")

    assert detail["status"] != "errored"
    assert [t["mocked"] for t in detail["tool_calls"]] == [True, True]
