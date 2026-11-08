"""Step 1 of test automation: a test run is a tagged simulation run, and two runs of two builds can be
compared and gated. Integration tests against the real API and a migrated SQLite database.

Mapping to the README: build label = ``agent_version``, case = scenario, repeat = trial.
Runs for the comparison tests are seeded directly, so pass/fail is exact instead of depending on the mock
simulator's pseudo-random behaviour.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    SimulatedCall,
    SimulationScenario,
    VoiceEvalMetricScore,
    VoiceEvalRun,
    VoiceEvalRunResult,
)
from tests.conftest import ORG, add_call, add_rule

API = "/api/v1/simulations"


# ── helpers ──────────────────────────────────────────────────────────────


def make_scenario(client: TestClient, key: str) -> int:
    response = client.post(f"{API}/scenarios", json={
        "key": key, "title": key.replace("_", " ").title(), "persona": "A caller.", "goal": "Get it done.",
        "user_script": ["Hello."], "expected_tool_calls": [{"name": "do_thing", "arguments": {}}],
    })
    assert response.status_code == 200, response.text
    scenario_id: int = response.json()["id"]
    return scenario_id


def seed_run(
    db: Session, build: str, outcomes: dict[str, list[bool]], *, rule_version: int = 1,
    metrics: dict[str, float] | None = None,
) -> int:
    """A finished simulated run: ``outcomes`` maps scenario key to the judge verdict of each repeat."""
    now = datetime.now(UTC)
    passed = sum(sum(v) for v in outcomes.values())
    total = sum(len(v) for v in outcomes.values())
    run = VoiceEvalRun(
        organization_id=ORG, trigger="simulation", source="simulated", agent_version=build, status="completed",
        started_at=now, completed_at=now, total_calls=total, passed_calls=passed, failed_calls=total - passed,
    )
    db.add(run)
    db.flush()
    for key, verdicts in outcomes.items():
        scenario = db.scalars(select(SimulationScenario).where(SimulationScenario.key == key)).one()
        for trial, ok in enumerate(verdicts, start=1):
            call_id = f"sim-{run.id}-{key}-{trial}"
            db.add(SimulatedCall(
                organization_id=ORG, run_id=run.id, call_id=call_id, scenario_id=scenario.id, scenario_key=key,
                scenario_title=scenario.title, trial=trial, agent_version=build, conversation={},
            ))
            db.add(VoiceEvalRunResult(
                organization_id=ORG, run_id=run.id, call_id=call_id, status="passed" if ok else "failed",
                passed=ok, rule_id=1, rule_version=rule_version,
            ))
            for metric, value in (metrics or {}).items():
                db.add(VoiceEvalMetricScore(
                    organization_id=ORG, run_id=run.id, call_id=call_id, metric=metric, group="accuracy",
                    method="deterministic", status="scored", value=value, unit="ratio",
                ))
    db.commit()
    return run.id


def compare(client: TestClient, baseline: int, candidate: int, **params: Any) -> Any:
    return client.get(f"{API}/compare-builds", params={"baseline_run_id": baseline, "candidate_run_id": candidate, **params})


def case_row(body: dict[str, Any], key: str) -> dict[str, Any]:
    row: dict[str, Any] = next(c for c in body["cases"] if c["scenario_key"] == key)
    return row


# ── test runs ────────────────────────────────────────────────────────────


def test_starting_a_run_returns_a_run_id_and_pending_status(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, "refund")

    response = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [scenario_id]})

    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["run_id"], int)
    assert body["status"] == "pending"


def test_each_executed_call_is_tagged_with_run_case_build_and_repeat(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, "refund")
    run_id = client.post(
        f"{API}/runs", json={"agent_version": "build-a", "trials": 2, "scenario_ids": [scenario_id]}
    ).json()["run_id"]

    first = client.get(f"{API}/calls/sim-{run_id}-refund-1").json()
    second = client.get(f"{API}/calls/sim-{run_id}-refund-2").json()

    assert (first["run_id"], first["case_id"], first["build_version"], first["repeat_index"]) == (
        run_id, scenario_id, "build-a", 1,
    )
    assert second["repeat_index"] == 2


def test_the_existing_eval_runner_scores_the_calls_of_a_test_run(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, "refund")
    run_id = client.post(
        f"{API}/runs", json={"agent_version": "build-a", "trials": 2, "scenario_ids": [scenario_id]}
    ).json()["run_id"]

    results = list(db.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id)))

    assert len(results) == 2
    assert all(r.status in {"passed", "failed"} and r.rule_version is not None for r in results)


def test_real_calls_and_their_evaluation_are_unaffected_by_test_runs(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_rule(db, provider="mock")
    add_call(db, settings, "real-1")
    scenario_id = make_scenario(client, "refund")
    client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [scenario_id]})

    accepted = client.post("/api/v1/voice-evals/run-now").json()

    assert accepted["call_count"] == 1
    run = client.get(f"/api/v1/voice-evals/runs/{accepted['run_id']}").json()
    assert {r["call_id"] for r in run["results"]} == {"real-1"}


def test_a_run_completes_only_after_all_its_calls_are_evaluated(client: TestClient, db: Session) -> None:
    from app.services import simulation as svc

    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, "refund")
    run, _rule, jobs = svc.start_simulation_run(db, ORG, 1, "build-a", 2, [scenario_id])
    assert len(jobs) == 2

    assert client.get(f"{API}/runs/{run.id}").json()["status"] != "completed"

    client.post(f"{API}/runs", json={"agent_version": "build-b", "trials": 2, "scenario_ids": [scenario_id]})
    finished = client.get(f"{API}/runs").json()["runs"]
    assert any(r["agent_version"] == "build-b" and r["status"] == "completed" for r in finished)


# ── comparison ───────────────────────────────────────────────────────────


def test_comparison_returns_per_case_results_for_the_same_cases(client: TestClient, db: Session) -> None:
    for key in ("refund", "address"):
        make_scenario(client, key)
    base = seed_run(db, "build-a", {"refund": [True], "address": [True]})
    cand = seed_run(db, "build-b", {"refund": [True], "address": [False]})

    body = compare(client, base, cand).json()

    assert {c["scenario_key"] for c in body["cases"]} == {"refund", "address"}
    assert case_row(body, "refund")["baseline_pass_rate"] == 1.0
    assert case_row(body, "address")["candidate_pass_rate"] == 0.0


def test_cases_in_only_one_run_are_listed_as_unmatched_and_not_counted(client: TestClient, db: Session) -> None:
    for key in ("refund", "address", "cancel"):
        make_scenario(client, key)
    base = seed_run(db, "build-a", {"refund": [True], "address": [True]})
    cand = seed_run(db, "build-b", {"refund": [True], "cancel": [False]})

    body = compare(client, base, cand).json()

    assert body["unmatched"] == {"baseline_only": ["address"], "candidate_only": ["cancel"]}
    assert [c["scenario_key"] for c in body["cases"]] == ["refund"]
    assert body["pass_rate_delta"] == 0.0


def test_pass_to_fail_is_a_regression_and_fail_to_pass_an_improvement(client: TestClient, db: Session) -> None:
    for key in ("refund", "address", "cancel"):
        make_scenario(client, key)
    base = seed_run(db, "build-a", {"refund": [True], "address": [False], "cancel": [True]})
    cand = seed_run(db, "build-b", {"refund": [False], "address": [True], "cancel": [True]})

    body = compare(client, base, cand).json()

    assert case_row(body, "refund")["change"] == "regression"
    assert case_row(body, "address")["change"] == "improvement"
    assert case_row(body, "cancel")["change"] == "unchanged"
    assert (body["regressions"], body["improvements"]) == (1, 1)


def test_summary_has_the_pass_rate_delta_and_each_metric_delta(client: TestClient, db: Session) -> None:
    for key in ("refund", "address"):
        make_scenario(client, key)
    base = seed_run(db, "build-a", {"refund": [True], "address": [False]}, metrics={"task_completion": 0.5})
    cand = seed_run(db, "build-b", {"refund": [True], "address": [True]}, metrics={"task_completion": 0.75})

    body = compare(client, base, cand).json()

    assert body["pass_rate_delta"] == 0.5
    deltas = {m["metric"]: m["delta"] for m in body["metric_deltas"]}
    assert deltas == {"task_completion": 0.25}


def test_runs_judged_by_different_rule_versions_are_rejected_unless_overridden(
    client: TestClient, db: Session
) -> None:
    make_scenario(client, "refund")
    base = seed_run(db, "build-a", {"refund": [True]}, rule_version=1)
    cand = seed_run(db, "build-b", {"refund": [True]}, rule_version=2)

    rejected = compare(client, base, cand)
    allowed = compare(client, base, cand, override=True)

    assert rejected.status_code == 422
    assert "rule version" in rejected.json()["detail"]
    assert allowed.status_code == 200
    assert allowed.json()["rule_version_mismatch"] is True


def test_with_repeats_the_comparison_uses_the_pass_rate_across_repeats(client: TestClient, db: Session) -> None:
    for key in ("refund", "address"):
        make_scenario(client, key)
    base = seed_run(db, "build-a", {"refund": [True, True, True], "address": [True, False, True]})
    cand = seed_run(db, "build-b", {"refund": [True, False, False], "address": [False, True, True]})

    body = compare(client, base, cand).json()

    refund = case_row(body, "refund")
    assert (refund["baseline_pass_rate"], refund["candidate_pass_rate"]) == (1.0, 0.333)
    assert refund["change"] == "regression"
    # same 2 of 3 on both builds, failing on different repeats: not a change
    assert case_row(body, "address")["change"] == "unchanged"


# ── release gate ─────────────────────────────────────────────────────────


def test_the_gate_blocks_on_regressions_or_a_low_pass_rate_and_says_why(client: TestClient, db: Session) -> None:
    for key in ("refund", "address"):
        make_scenario(client, key)
    base = seed_run(db, "build-a", {"refund": [True], "address": [True]})
    worse = seed_run(db, "build-b", {"refund": [True], "address": [False]})
    same = seed_run(db, "build-c", {"refund": [True], "address": [True]})

    blocked = compare(client, base, worse, max_regressions=0, min_pass_rate=0.75).json()["gate"]
    ready = compare(client, base, same, max_regressions=0, min_pass_rate=0.75).json()["gate"]

    assert blocked["verdict"] == "block"
    assert len(blocked["reasons"]) == 2  # one regression above the limit, and 50% under the 75% bar
    assert ready == {"verdict": "pass", "reasons": []}


def test_a_quarantined_case_still_shows_its_result_but_never_blocks_the_gate(client: TestClient, db: Session) -> None:
    refund_id = make_scenario(client, "refund")
    make_scenario(client, "address")
    base = seed_run(db, "build-a", {"refund": [True], "address": [True]})
    cand = seed_run(db, "build-b", {"refund": [False], "address": [True]})

    quarantined = client.post(f"{API}/scenarios/{refund_id}/quarantine", json={"quarantined": True})
    body = compare(client, base, cand, max_regressions=0, min_pass_rate=1.0).json()

    assert quarantined.status_code == 200
    refund = case_row(body, "refund")
    assert (refund["change"], refund["quarantined"]) == ("regression", True)
    assert body["regressions"] == 0
    assert body["pass_rate_delta"] == 0.0
    assert body["gate"]["verdict"] == "pass"
