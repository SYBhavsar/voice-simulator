"""Open a run over a set of calls and evaluate them in the background."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.judge.chunking import chunk_calls
from app.services.rules import get_voice_judge_rule
from app.services.runs import complete_voice_run_if_finished, record_voice_run_result, start_voice_run
from app.services.voice_runner import Outcome, evaluate_voice_call, recording_mb

logger = logging.getLogger(__name__)


def record_outcome(session: Session, run_id: int, org_id: int, call_id: str, outcome: Outcome) -> None:
    """Freeze one call's outcome, with everything that judged it, against the run."""
    record_voice_run_result(
        session, run_id, org_id=org_id, call_id=call_id, status=outcome.status,
        finding_count=outcome.finding_count, error=outcome.error, rule_id=outcome.rule_id,
        rule_version=outcome.rule_version, prompt_hash=outcome.prompt_hash,
        judge_provider=outcome.judge_provider, judge_model=outcome.judge_model, findings=outcome.findings,
        turn_count=outcome.turn_count, metrics=outcome.metrics, criteria=outcome.criteria,
    )


def open_run(session: Session, org_id: int, call_ids: list[str], *, trigger: str, triggered_by: int | None) -> int:
    """Create the run row up front so the UI can poll it while the work is still queued."""
    return start_voice_run(
        session, org_id=org_id, call_count=len(call_ids), trigger=trigger, triggered_by=triggered_by
    ).id


def execute_run(factory: sessionmaker[Session], org_id: int, run_id: int, call_ids: list[str]) -> None:
    """Evaluate every call in chunks, record each outcome against the run, then close it."""
    settings = get_settings()
    with factory() as session:
        chunks = chunk_calls(
            call_ids,
            lambda cid: recording_mb(session, org_id, cid),
            max_calls=settings.voice_evaluation_batch_size,
            max_mb=settings.voice_evaluation_batch_mb,
        )
        # Pinned for the whole run: every call is judged by the version the run started with.
        rule = get_voice_judge_rule(session, org_id)
    for chunk in chunks:
        with factory() as session:
            logger.info("Voice eval: %d call(s)", len(chunk))
            for call_id in chunk:
                try:
                    outcome = evaluate_voice_call(session, org_id, call_id, rule)
                except Exception as exc:
                    # A failed write leaves the session unusable until rolled back, and the errored
                    # result below is the only trace of this failure.
                    session.rollback()
                    outcome = Outcome("errored", error=f"Failed to evaluate: {exc}")
                # Always recorded: an unrecorded call keeps the run short of its total forever.
                record_outcome(session, run_id, org_id, call_id, outcome)
            complete_voice_run_if_finished(session, run_id)
