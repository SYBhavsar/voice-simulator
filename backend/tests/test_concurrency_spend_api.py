"""Step 2b of test automation: run calls in parallel up to a cap, estimate what a run will cost, and stop a
run from starting new calls once its spend cap would be exceeded.

Cost is a configured per-call figure (``SIM_COST_PER_CALL``, default 0.38): the demo has no real spend.
A call is started only if the spend so far plus its cost stays within the cap, so the cap is never exceeded.
Calls already in flight always finish. The stand-in agent is replaced per test where timing matters.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import VoiceEvalRunResult
from app.simulation import factory
from app.simulation.base import Scenario, SimulationOutput
from app.simulation.mock import render_call
from tests.conftest import add_rule

API = "/api/v1/simulations"


# ── helpers ──────────────────────────────────────────────────────────────


def set_cost(monkeypatch: pytest.MonkeyPatch, per_call: float) -> None:
    monkeypatch.setenv("SIM_COST_PER_CALL", str(per_call))
    get_settings.cache_clear()


class InFlight:
    """A stand-in agent that records how many calls are being played at the same moment."""

    def __init__(self) -> None:
        self.now = 0
        self.peak = 0
        self.lock = threading.Lock()

    def __call__(self, *, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
        with self.lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
        time.sleep(0.1)
        with self.lock:
            self.now -= 1
        return render_call(scenario, scenario_id, agent_version, [("book_slot", {})], b"\x01" * 32, 0.5)


def make_scenarios(client: TestClient, count: int) -> list[int]:
    ids: list[int] = []
    for n in range(count):
        response = client.post(f"{API}/scenarios", json={
            "key": f"case_{n}", "title": f"Case {n}", "persona": "A caller.", "goal": "Get it done.",
            "user_script": ["Hello."], "expected_tool_calls": [{"name": "book_slot", "arguments": {}}],
        })
        assert response.status_code == 200, response.text
        ids.append(response.json()["id"])
    return ids


def start(client: TestClient, ids: list[int], trials: int = 1, **options: Any) -> Any:
    return client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": trials, "scenario_ids": ids, **options})


def estimate(client: TestClient, ids: list[int], trials: int, **params: Any) -> dict[str, Any]:
    response = client.get(f"{API}/estimate", params={"scenario_ids": ids, "trials": trials, **params})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def statuses(db: Session, run_id: int) -> list[str]:
    return [r.status for r in db.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id))]


# ── starting a run with limits ───────────────────────────────────────────


def test_a_run_accepts_a_concurrency_cap_and_a_spend_cap(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 1)

    response = start(client, ids, max_concurrent=4, spend_cap=5.0)

    assert response.status_code == 200


@pytest.mark.parametrize("options", [
    {"max_concurrent": 0}, {"max_concurrent": 11}, {"spend_cap": 0}, {"spend_cap": -1.0},
])
def test_limits_outside_their_range_are_rejected(client: TestClient, db: Session, options: dict[str, Any]) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 1)

    assert start(client, ids, **options).status_code == 422


# ── estimate ─────────────────────────────────────────────────────────────


def test_the_estimate_gives_the_call_count_a_cost_range_and_a_shorter_time_with_more_concurrency(
    client: TestClient,
) -> None:
    ids = make_scenarios(client, 2)

    serial = estimate(client, ids, trials=3, max_concurrent=1)
    parallel = estimate(client, ids, trials=3, max_concurrent=4)

    assert serial["calls"] == 6
    assert serial["cost_low"] == pytest.approx(6 * 0.38)
    assert serial["cost_high"] == pytest.approx(6 * 0.38 * 1.4)
    assert parallel["seconds"] < serial["seconds"]


def test_the_estimate_says_whether_the_spend_cap_covers_the_run(client: TestClient) -> None:
    ids = make_scenarios(client, 2)  # 4 calls: 1.52 to 2.128

    below = estimate(client, ids, trials=2, spend_cap=1.0)["cap_status"]
    inside = estimate(client, ids, trials=2, spend_cap=1.8)["cap_status"]
    covers = estimate(client, ids, trials=2, spend_cap=3.0)["cap_status"]
    none = estimate(client, ids, trials=2)["cap_status"]

    assert (below, inside, covers, none) == ("below", "inside", "covers", None)


# ── concurrency ──────────────────────────────────────────────────────────


def test_a_run_never_has_more_calls_active_than_its_cap_and_all_complete(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    agent = InFlight()
    monkeypatch.setitem(factory._SIMULATORS, "mock", agent)
    ids = make_scenarios(client, 3)

    run_id = start(client, ids, trials=2, max_concurrent=3).json()["run_id"]

    assert 1 < agent.peak <= 3
    assert len(statuses(db, run_id)) == 6
    assert client.get(f"{API}/runs/{run_id}").json()["status"] == "completed"


def test_with_a_cap_of_one_calls_run_strictly_one_at_a_time(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    agent = InFlight()
    monkeypatch.setitem(factory._SIMULATORS, "mock", agent)
    ids = make_scenarios(client, 3)

    start(client, ids, trials=1, max_concurrent=1)

    assert agent.peak == 1


# ── spend cap ────────────────────────────────────────────────────────────


def test_a_run_stops_starting_calls_when_the_next_one_would_exceed_the_spend_cap(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 5)

    run_id = start(client, ids, trials=1, spend_cap=2.5, max_concurrent=1).json()["run_id"]

    assert sorted(statuses(db, run_id)).count("skipped") == 3
    assert len([s for s in statuses(db, run_id) if s != "skipped"]) == 2


def test_a_capped_run_reports_its_status_spend_and_skipped_calls(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 5)

    run_id = start(client, ids, trials=1, spend_cap=2.5, max_concurrent=1).json()["run_id"]
    detail = client.get(f"{API}/runs/{run_id}").json()

    assert detail["status"] == "capped"
    assert (detail["spent"], detail["spend_cap"], detail["skipped_calls"]) == (2.0, 2.5, 3)


def test_a_run_without_a_cap_completes_every_call_and_reports_its_spend(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 3)

    run_id = start(client, ids, trials=1).json()["run_id"]
    detail = client.get(f"{API}/runs/{run_id}").json()

    assert detail["status"] == "completed"
    assert (detail["spent"], detail["spend_cap"], detail["skipped_calls"]) == (3.0, None, 0)


def test_skipped_calls_are_not_counted_as_passes_failures_or_errors(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 5)

    run_id = start(client, ids, trials=1, spend_cap=2.5, max_concurrent=1).json()["run_id"]
    detail = client.get(f"{API}/runs/{run_id}").json()

    assert detail["passed_calls"] + detail["failed_calls"] == 2
    assert "errored" not in statuses(db, run_id)
