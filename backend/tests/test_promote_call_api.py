"""Step 3 of test automation: promote an evaluated production call to a test case.

The case's script is what the customer said; it keeps a link to the source call and the judge findings that
made it worth promoting. It has no tool expectations (a production verdict has findings, not tool calls), so
the rubric judge alone scores it. The source call is never modified.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.gaf.models import GafVoiceChat
from app.models import SimulationScenario, VoiceEval, VoiceEvalRun, VoiceEvalRunResult
from tests.conftest import GAF_ORG, ORG, add_call, add_rule

API = "/api/v1/simulations"
PROMOTE = "/api/v1/voice-evals/calls/{call_id}/promote"

TRANSCRIPT: list[dict[str, str]] = [
    {"speaker": "agent", "text": "Hello, how can I help?"},
    {"speaker": "customer", "text": "I need 151 back for my order."},
    {"speaker": "agent", "text": "Done, refunded."},
    {"speaker": "customer", "text": "Great, thanks."},
]
FINDINGS: list[dict[str, Any]] = [{"message": "Refunded above the 150 limit.", "turn": 3}]


def add_evaluated(
    db: Session, settings: Settings, call_id: str, transcript: list[dict[str, str]] | None = None
) -> None:
    add_call(db, settings, call_id)
    now = datetime.now(UTC)
    db.add(VoiceEval(
        organization_id=ORG, call_id=call_id, channel="plivo", passed=False,
        transcript=TRANSCRIPT if transcript is None else transcript, turn_count=4,
        judge_verdict={"pass": False, "errors": FINDINGS}, created_at=now, updated_at=now,
    ))
    db.commit()


def promote(client: TestClient, call_id: str) -> Any:
    return client.post(PROMOTE.format(call_id=call_id))


def scenario_count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(SimulationScenario)) or 0)


# ── creating the case ────────────────────────────────────────────────────


def test_promoting_a_call_creates_a_case_scripted_from_what_the_customer_said(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")

    response = promote(client, "real-1")

    assert response.status_code == 200
    body = response.json()
    assert body["created"] is True
    case = body["scenario"]
    assert case["user_script"] == ["I need 151 back for my order.", "Great, thanks."]
    assert case["title"] and case["goal"]
    assert case["expected_tool_calls"] == [] and case["forbidden_tool_calls"] == []


# What the evaluator really stores: numbered turns with a role (user or bot) and the words in "content".
STORED_TRANSCRIPT: list[dict[str, Any]] = [
    {"turn": 1, "role": "bot", "content": "Hello, how can I help?"},
    {"turn": 2, "role": "user", "content": "I need 151 back for my order."},
    {"turn": 3, "role": "bot", "content": "Done, refunded."},
    {"turn": 4, "role": "user", "content": "Great, thanks."},
]


def test_a_call_with_the_transcript_shape_the_evaluator_stores_can_be_promoted(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1", transcript=STORED_TRANSCRIPT)

    response = promote(client, "real-1")

    assert response.status_code == 200
    assert response.json()["scenario"]["user_script"] == ["I need 151 back for my order.", "Great, thanks."]


def test_the_case_keeps_a_link_to_its_source_call_and_the_findings_behind_it(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")

    promote(client, "real-1")
    listed = client.get(f"{API}/scenarios").json()["scenarios"]

    case = next(s for s in listed if s["source_call_id"] == "real-1")
    assert [f["message"] for f in case["origin_findings"]] == ["Refunded above the 150 limit."]


def test_promotion_leaves_the_source_call_and_its_verdict_untouched(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")
    runs_before = db.scalar(select(func.count()).select_from(VoiceEvalRun))
    verdict_before = db.scalars(select(VoiceEval)).one().judge_verdict

    promote(client, "real-1")

    db.expire_all()
    assert db.scalars(select(VoiceEval)).one().judge_verdict == verdict_before
    assert db.scalar(select(func.count()).select_from(VoiceEvalRun)) == runs_before


# ── what cannot be promoted ──────────────────────────────────────────────


def test_a_call_that_was_never_evaluated_cannot_be_promoted(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_call(db, settings, "raw-1")

    assert promote(client, "raw-1").status_code == 422
    assert scenario_count(db) == 0


def test_a_call_that_was_never_evaluated_is_promoted_from_gafs_own_transcript(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_call(db, settings, "raw-2")
    engine = create_engine(settings.gaf_db_url)
    with Session(engine) as gaf:
        for role, words in (("bot", "Hello, how can I help?"), ("user", "I want to cancel my order"),
                            ("bot", "Sure."), ("user", "Order 123 please")):
            gaf.add(GafVoiceChat(
                org_id=GAF_ORG, call_id="raw-2", role=role, type="audio_call_transcript",
                message={"content": words}, created_at=datetime.now(),
            ))
        gaf.commit()
    engine.dispose()

    response = promote(client, "raw-2")

    assert response.status_code == 200, response.text
    scenario = response.json()["scenario"]
    assert scenario["user_script"] == ["I want to cancel my order", "Order 123 please"]
    assert scenario["source_call_id"] == "raw-2" and scenario["origin_findings"] == []
    assert db.scalars(select(VoiceEval)).first() is None  # promoting did not judge the call


def test_a_call_with_no_customer_turns_cannot_be_promoted(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "quiet-1", transcript=[{"speaker": "agent", "text": "Hello?"}])

    assert promote(client, "quiet-1").status_code == 422
    assert scenario_count(db) == 0


def test_an_unknown_call_is_not_found(client: TestClient, db: Session) -> None:
    assert promote(client, "nope").status_code == 404
    assert scenario_count(db) == 0


# ── repeat promotion ─────────────────────────────────────────────────────


def test_promoting_the_same_call_twice_returns_the_existing_case(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")

    first = promote(client, "real-1").json()
    again = promote(client, "real-1").json()

    assert again["created"] is False
    assert again["scenario"]["id"] == first["scenario"]["id"]
    assert scenario_count(db) == 1


# ── using the case ───────────────────────────────────────────────────────


def test_a_promoted_case_runs_in_a_simulation_and_is_scored_by_the_rubric_judge(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_rule(db, provider="mock")
    add_evaluated(db, settings, "real-1")
    case_id = promote(client, "real-1").json()["scenario"]["id"]

    started = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [case_id]})

    assert started.status_code == 200
    run_id = started.json()["run_id"]
    assert client.get(f"{API}/runs/{run_id}").json()["status"] == "completed"
    results = list(db.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id)))
    assert [r.status for r in results] and all(r.status in {"passed", "failed"} for r in results)


def test_a_promoted_case_can_be_excluded_from_the_release_check(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")
    case_id = promote(client, "real-1").json()["scenario"]["id"]

    response = client.post(f"{API}/scenarios/{case_id}/quarantine", json={"quarantined": True})

    assert response.status_code == 200
    assert response.json()["quarantined"] is True
