"""Step 2 of test automation: a person can record a decision on a scored simulated call, and the build
comparison can count that decision instead of the scorer's verdict. Integration tests against the real API.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SimulatedCall, VoiceEvalRunResult
from tests.test_build_comparison_api import API, case_row, compare, make_scenario, seed_run


def review(client: TestClient, call_id: str, verdict: str, **extra: Any) -> Any:
    return client.put(f"{API}/calls/{call_id}/review", json={"verdict": verdict, **extra})


def call(client: TestClient, call_id: str) -> Any:
    return client.get(f"{API}/calls/{call_id}").json()


def one_run(client: TestClient, db: Session) -> tuple[int, str]:
    make_scenario(client, "refund")
    run_id = seed_run(db, "build-a", {"refund": [True]})
    for row in db.scalars(select(SimulatedCall)):  # call detail reads the played conversation
        row.conversation = {"turns": [], "tool_calls": []}
    db.commit()
    return run_id, f"sim-{run_id}-refund-1"


# ── recording a decision ─────────────────────────────────────────────────


def test_a_call_has_no_human_decision_until_one_is_recorded(client: TestClient, db: Session) -> None:
    _, call_id = one_run(client, db)

    assert call(client, call_id)["human"] is None


def test_agreeing_with_the_scorer_is_derived_from_the_two_verdicts(client: TestClient, db: Session) -> None:
    _, call_id = one_run(client, db)

    response = review(client, call_id, "pass", note="Sounds right.")

    assert response.status_code == 200
    human = call(client, call_id)["human"]
    assert (human["verdict"], human["agree"], human["note"], human["reason"]) == ("pass", True, "Sounds right.", None)
    assert human["reviewed_at"]


def test_overruling_keeps_the_scorers_verdict_and_records_the_reason(client: TestClient, db: Session) -> None:
    _, call_id = one_run(client, db)

    review(client, call_id, "fail", reason="Scorer missed an issue")

    body = call(client, call_id)
    assert body["human"]["agree"] is False
    assert body["human"]["reason"] == "Scorer missed an issue"
    assert body["passed"] is True  # the scorer's own verdict is untouched
    db.expire_all()
    assert db.scalars(select(VoiceEvalRunResult)).one().passed is True


def test_a_second_decision_replaces_the_first(client: TestClient, db: Session) -> None:
    _, call_id = one_run(client, db)
    review(client, call_id, "fail", reason="Scorer too strict")

    review(client, call_id, "pass")

    human = call(client, call_id)["human"]
    assert (human["verdict"], human["agree"], human["reason"]) == ("pass", True, None)


def test_a_decision_can_be_cleared(client: TestClient, db: Session) -> None:
    _, call_id = one_run(client, db)
    review(client, call_id, "fail")

    response = client.delete(f"{API}/calls/{call_id}/review")

    assert response.status_code == 200
    assert call(client, call_id)["human"] is None


def test_reviewing_an_unknown_call_is_not_found(client: TestClient) -> None:
    assert review(client, "sim-9-nothing-1", "pass").status_code == 404
    assert client.delete(f"{API}/calls/sim-9-nothing-1/review").status_code == 404


def test_a_call_that_errored_cannot_be_reviewed(client: TestClient, db: Session) -> None:
    _, call_id = one_run(client, db)
    result = db.scalars(select(VoiceEvalRunResult)).one()
    result.status = "errored"
    result.passed = None
    db.commit()

    assert review(client, call_id, "pass").status_code == 422


def test_a_verdict_must_be_pass_or_fail(client: TestClient, db: Session) -> None:
    _, call_id = one_run(client, db)

    assert review(client, call_id, "maybe").status_code == 422


# ── run detail ───────────────────────────────────────────────────────────


def test_run_detail_counts_reviewed_and_overruled_calls(client: TestClient, db: Session) -> None:
    make_scenario(client, "refund")
    run_id = seed_run(db, "build-a", {"refund": [True, True, False]})
    review(client, f"sim-{run_id}-refund-1", "pass")
    review(client, f"sim-{run_id}-refund-2", "fail")

    body = client.get(f"{API}/runs/{run_id}").json()

    assert (body["reviewed_calls"], body["overruled_calls"]) == (2, 1)
    rows = {r["call_id"]: r for r in body["calls"]}
    assert rows[f"sim-{run_id}-refund-1"]["human_verdict"] == "pass"
    assert rows[f"sim-{run_id}-refund-2"]["human_verdict"] == "fail"
    assert rows[f"sim-{run_id}-refund-3"]["human_verdict"] is None


# ── the comparison ───────────────────────────────────────────────────────


def seeded_pair(client: TestClient, db: Session) -> tuple[int, int]:
    """Scorer says the candidate regressed on refund; a person will say it did not."""
    make_scenario(client, "refund")
    make_scenario(client, "billing")
    base = seed_run(db, "build-a", {"refund": [True], "billing": [True]})
    cand = seed_run(db, "build-b", {"refund": [False], "billing": [True]})
    return base, cand


def test_human_decisions_count_in_the_comparison_by_default(client: TestClient, db: Session) -> None:
    base, cand = seeded_pair(client, db)
    review(client, f"sim-{cand}-refund-1", "pass", reason="Scorer too strict")

    body = compare(client, base, cand).json()

    assert body["use_human"] is True
    row = case_row(body, "refund")
    assert (row["candidate_pass_rate"], row["change"], row["human_involved"]) == (1.0, "unchanged", True)
    assert case_row(body, "billing")["human_involved"] is False
    assert (body["regressions"], body["pass_rate_delta"], body["gate"]["verdict"]) == (0, 0.0, "pass")
    assert (body["baseline_overruled"], body["candidate_overruled"]) == (0, 1)


def test_human_decisions_can_be_left_out_of_the_comparison(client: TestClient, db: Session) -> None:
    base, cand = seeded_pair(client, db)
    review(client, f"sim-{cand}-refund-1", "pass", reason="Scorer too strict")

    body = compare(client, base, cand, use_human="false").json()

    assert body["use_human"] is False
    row = case_row(body, "refund")
    assert (row["candidate_pass_rate"], row["change"]) == (0.0, "regression")
    assert (body["regressions"], body["gate"]["verdict"]) == (1, "block")


def test_an_agreeing_decision_changes_nothing_but_is_counted_as_involved(client: TestClient, db: Session) -> None:
    base, cand = seeded_pair(client, db)
    review(client, f"sim-{cand}-refund-1", "fail")

    body = compare(client, base, cand).json()

    assert case_row(body, "refund")["change"] == "regression"
    assert case_row(body, "refund")["human_involved"] is True
    assert body["candidate_overruled"] == 0


def test_a_person_can_turn_a_scorer_pass_into_a_blocking_regression(client: TestClient, db: Session) -> None:
    base, cand = seeded_pair(client, db)
    review(client, f"sim-{cand}-billing-1", "fail", reason="Scorer missed an issue")

    body = compare(client, base, cand).json()

    assert case_row(body, "billing")["change"] == "regression"
    assert body["gate"]["verdict"] == "block"
