"""Voice evaluation run history. A run freezes what it found per call, so history never changes
when a call is re-evaluated."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from app.metrics import MetricScore
from app.models import VoiceEvalMetricScore, VoiceEvalRun, VoiceEvalRunResult
from app.schemas.voice_eval import MetricSummary


def start_voice_run(
    session: Session, *, org_id: int, call_count: int, trigger: str, triggered_by: int | None,
    source: str = "production", agent_version: str | None = None,
) -> VoiceEvalRun:
    now = datetime.now(UTC)
    run = VoiceEvalRun(
        organization_id=org_id,
        triggered_by=triggered_by,
        trigger=trigger,
        source=source,
        agent_version=agent_version,
        status="running",
        started_at=now,
        total_calls=call_count,
        passed_calls=0,
        failed_calls=0,
        created_at=now,
        updated_at=now,
    )
    session.add(run)
    session.commit()
    return run


def record_voice_run_result(
    session: Session,
    run_id: int,
    *,
    org_id: int,
    call_id: str,
    status: str,
    finding_count: int = 0,
    error: str | None = None,
    rule_id: int | None = None,
    rule_version: int | None = None,
    prompt_hash: str | None = None,
    judge_provider: str | None = None,
    judge_model: str | None = None,
    findings: list[dict[str, Any]] | None = None,
    turn_count: int = 0,
    metrics: tuple[MetricScore, ...] = (),
    criteria: list[dict[str, Any]] | None = None,
) -> None:
    """Freeze one call's outcome, replacing a retried job's earlier row so it is not counted twice."""
    passed = {"passed": True, "failed": False}.get(status)
    existing = session.scalars(
        select(VoiceEvalRunResult).where(
            VoiceEvalRunResult.run_id == run_id, VoiceEvalRunResult.call_id == call_id
        )
    ).first()
    if existing is not None:
        existing.status, existing.passed = status, passed
        existing.finding_count, existing.error = finding_count, error
        existing.rule_id, existing.rule_version, existing.prompt_hash = rule_id, rule_version, prompt_hash
        existing.judge_provider, existing.judge_model = judge_provider, judge_model
        existing.findings, existing.turn_count = findings, turn_count
        existing.criteria = criteria
    else:
        session.add(
            VoiceEvalRunResult(
                organization_id=org_id, run_id=run_id, call_id=call_id, status=status, passed=passed,
                finding_count=finding_count, error=error, created_at=datetime.now(UTC),
                rule_id=rule_id, rule_version=rule_version, prompt_hash=prompt_hash,
                judge_provider=judge_provider, judge_model=judge_model, findings=findings,
                turn_count=turn_count, criteria=criteria,
            )
        )
    _replace_metrics(session, run_id, org_id, call_id, metrics)
    session.commit()


def _replace_metrics(
    session: Session, run_id: int, org_id: int, call_id: str, metrics: tuple[MetricScore, ...]
) -> None:
    """A retried job's earlier scores are swapped out so a call is never scored twice in a run."""
    session.execute(
        delete(VoiceEvalMetricScore).where(
            VoiceEvalMetricScore.run_id == run_id, VoiceEvalMetricScore.call_id == call_id
        )
    )
    now = datetime.now(UTC)
    for m in metrics:
        session.add(
            VoiceEvalMetricScore(
                organization_id=org_id, run_id=run_id, call_id=call_id, metric=m.metric, group=m.group.value,
                method=m.method.value, status=m.status.value, value=m.value, unit=m.unit, detail=m.detail,
                created_at=now,
            )
        )


def voice_run_progress(session: Session, run: VoiceEvalRun) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "errored": 0, "skipped": 0}
    rows = session.execute(
        select(VoiceEvalRunResult.status, func.count())
        .where(VoiceEvalRunResult.run_id == run.id)
        .group_by(VoiceEvalRunResult.status)
    ).all()
    for status, count in rows:
        counts[status] = counts.get(status, 0) + count
    return {"total": run.total_calls, "done": sum(counts.values()), **counts}


def calls_done(session: Session, run_ids: list[int]) -> dict[int, int]:
    done = dict.fromkeys(run_ids, 0)
    if not run_ids:
        return done
    rows = session.execute(
        select(VoiceEvalRunResult.run_id, func.count())
        .where(VoiceEvalRunResult.run_id.in_(run_ids))
        .group_by(VoiceEvalRunResult.run_id)
    ).all()
    done.update({run_id: count for run_id, count in rows})
    return done


def complete_voice_run_if_finished(session: Session, run_id: int) -> None:
    """Close the run once every queued call has a recorded result."""
    run = session.get(VoiceEvalRun, run_id)
    if run is None or run.status == "completed":
        return
    progress = voice_run_progress(session, run)
    if progress["done"] < run.total_calls:
        return
    run.passed_calls = progress["passed"]
    run.failed_calls = progress["failed"]
    run.status = "completed"
    run.completed_at = datetime.now(UTC)
    run.updated_at = run.completed_at
    session.commit()


def metric_summary(session: Session, run_id: int) -> list[MetricSummary]:
    scored = VoiceEvalMetricScore.status == "scored"
    rows = session.execute(
        select(
            VoiceEvalMetricScore.metric, VoiceEvalMetricScore.group, VoiceEvalMetricScore.method,
            VoiceEvalMetricScore.unit,
            func.avg(case((scored, VoiceEvalMetricScore.value))),
            func.sum(case((scored, 1), else_=0)),
            func.sum(case((scored, 0), else_=1)),
        )
        .where(VoiceEvalMetricScore.run_id == run_id)
        .group_by(
            VoiceEvalMetricScore.metric, VoiceEvalMetricScore.group, VoiceEvalMetricScore.method,
            VoiceEvalMetricScore.unit,
        )
        .order_by(func.min(VoiceEvalMetricScore.id))
    ).all()
    return [
        MetricSummary(
            metric=metric, group=group, method=method, unit=unit,
            mean=round(float(mean), 3) if mean is not None else None,
            scored_calls=int(n_scored or 0), not_applicable_calls=int(n_na or 0),
        )
        for metric, group, method, unit, mean, n_scored, n_na in rows
    ]
