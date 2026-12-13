from __future__ import annotations

import math
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, sessionmaker

from app import storage
from app.audio import AudioError
from app.database import get_session, get_session_factory
from app.deps import CurrentUser, get_current_user
from app.models import User, VoiceEval, VoiceEvalMetricScore, VoiceEvalRun, VoiceEvalRunResult
from app.schemas.simulation import (
    CallPreviews,
    PreviewBatchRequest,
    PromoteBatchRequest,
    PromoteBatchResult,
    PromoteResult,
)
from app.schemas.voice_eval import (
    CallDetail,
    CallPage,
    CriterionOut,
    EvalPage,
    EvalRow,
    EvalSummary,
    Finding,
    MetricOut,
    RunAccepted,
    RunDetail,
    RunList,
    RunRequest,
    RunResultRow,
    RunSummary,
    Verdict,
    VoiceEvalDetail,
)
from app.services import promotion
from app.services.dispatch import execute_run, open_run
from app.services.rules import get_voice_judge_rule
from app.services.runs import calls_done, metric_summary
from app.services.simulation import SimulationValidationError, scenario_to_out
from app.services.voice_calls import (
    RESULTS,
    describe_calls,
    find_voice_call,
    list_voice_calls,
    unevaluated_recorded_call_ids,
)

router = APIRouter(prefix="/api/v1/voice-evals", tags=["Voice Eval"])

SessionDep = Annotated[Session, Depends(get_session)]
FactoryDep = Annotated["sessionmaker[Session]", Depends(get_session_factory)]
UserDep = Annotated[CurrentUser, Depends(get_current_user)]

# Worst-first, so the calls that need attention lead the drill-down.
_STATUS_RANK = {"passed": 0, "skipped": 1, "errored": 2, "failed": 3}


def _check_result(result: str | None) -> None:
    if result is not None and result not in RESULTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"result must be one of {list(RESULTS)}")


def _require_voice_judge(session: Session, user: CurrentUser) -> None:
    if get_voice_judge_rule(session, user.organization_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No active voice judge is configured. Add one in Eval Settings first.",
        )


def _accepted(count: int, run_id: int) -> RunAccepted:
    return RunAccepted(
        accepted=True, call_count=count, run_id=run_id, message=f"{count} call(s) queued for evaluation"
    )


@router.get("/calls")
def list_calls(
    session: SessionDep,
    user: UserDep,
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 15,
    channel: str | None = None,
    search: str | None = None,
    result: str | None = None,
) -> CallPage:
    """Every voice call the org has, merged across channels, each carrying its latest verdict."""
    _check_result(result)
    data = list_voice_calls(
        session, user.organization_id, search=search, channel=channel, result=result, page=page, per_page=per_page
    )
    data.judge_configured = get_voice_judge_rule(session, user.organization_id) is not None
    return data


@router.get("/evals")
def list_evals(
    session: SessionDep,
    user: UserDep,
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 15,
    channel: str | None = None,
    search: str | None = None,
    result: str | None = None,
) -> EvalPage:
    """The calls that have been evaluated, each with its latest verdict: the results table."""
    _check_result(result)
    data = list_voice_calls(
        session, user.organization_id, search=search, channel=channel, result=result,
        page=page, per_page=per_page, evaluated_only=True,
    )
    return EvalPage(
        **data.model_dump(exclude={"data"}),
        data=[EvalRow(**row.model_dump(), id=row.eval_id) for row in data.data],
    ).model_copy(update={"judge_configured": get_voice_judge_rule(session, user.organization_id) is not None})


@router.post("/run")
def run_voice_evals(
    body: RunRequest, tasks: BackgroundTasks, session: SessionDep, factory: FactoryDep, user: UserDep
) -> RunAccepted:
    """Judge the given calls in the background."""
    if not body.call_ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="call_ids (non-empty list) is required")
    _require_voice_judge(session, user)
    # A repeat within one request is the same call: counting it twice would open a run that waits
    # forever for a second result the unique (run, call) row can never hold.
    ids = list(dict.fromkeys(body.call_ids))
    run_id = open_run(session, user.organization_id, ids, trigger="selected", triggered_by=user.id)
    tasks.add_task(execute_run, factory, user.organization_id, run_id, ids)
    return _accepted(len(ids), run_id)


@router.post("/run-now")
def run_voice_evals_now(
    tasks: BackgroundTasks, session: SessionDep, factory: FactoryDep, user: UserDep
) -> RunAccepted:
    """Evaluate every recorded call that has never been evaluated."""
    _require_voice_judge(session, user)
    ids = unevaluated_recorded_call_ids(session, user.organization_id)
    if not ids:
        return RunAccepted(accepted=False, call_count=0, message="No recorded calls pending evaluation")
    run_id = open_run(session, user.organization_id, ids, trigger="run-now", triggered_by=user.id)
    tasks.add_task(execute_run, factory, user.organization_id, run_id, ids)
    return _accepted(len(ids), run_id)


def _serialize_run(session: Session, run: VoiceEvalRun, done: int | None = None) -> RunSummary:
    triggered_by = session.get(User, run.triggered_by) if run.triggered_by is not None else None
    return RunSummary(
        id=run.id, trigger=run.trigger, triggered_by=triggered_by.name if triggered_by else None,
        status=run.status, started_at=run.started_at, completed_at=run.completed_at,
        total_calls=run.total_calls, passed_calls=run.passed_calls, failed_calls=run.failed_calls,
        done_calls=done, source=run.source, agent_version=run.agent_version,
    )


@router.get("/runs")
def list_runs(session: SessionDep, user: UserDep, limit: Annotated[int, Query(le=100)] = 25) -> RunList:
    """Past voice evaluation runs, newest first."""
    runs = list(
        session.scalars(
            select(VoiceEvalRun)
            .where(VoiceEvalRun.organization_id == user.organization_id)
            .order_by(VoiceEvalRun.id.desc())
            .limit(limit)
        )
    )
    done = calls_done(session, [r.id for r in runs if r.status == "running"])
    return RunList(runs=[_serialize_run(session, r, done.get(r.id)) for r in runs])


def _scores_by_call(session: Session, run_id: int, call_ids: list[str]) -> dict[str, list[MetricOut]]:
    by_call: dict[str, list[MetricOut]] = {}
    if not call_ids:
        return by_call
    rows = session.scalars(
        select(VoiceEvalMetricScore)
        .where(VoiceEvalMetricScore.run_id == run_id, VoiceEvalMetricScore.call_id.in_(call_ids))
        .order_by(VoiceEvalMetricScore.id)
    )
    for m in rows:
        by_call.setdefault(m.call_id, []).append(
            MetricOut(
                metric=m.metric, group=m.group, method=m.method, status=m.status, value=m.value,
                unit=m.unit, detail=m.detail,
            )
        )
    return by_call


@router.get("/runs/{run_id}")
def run_detail(
    run_id: int,
    session: SessionDep,
    user: UserDep,
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RunDetail:
    """One run, with a page of the calls it covered and what it found for each, worst first."""
    run = session.scalars(
        select(VoiceEvalRun).where(VoiceEvalRun.id == run_id, VoiceEvalRun.organization_id == user.organization_id)
    ).first()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Run not found")

    rank = case(_STATUS_RANK, value=VoiceEvalRunResult.status, else_=0)
    total = session.scalar(
        select(func.count()).select_from(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id)
    ) or 0
    results = list(
        session.scalars(
            select(VoiceEvalRunResult)
            .where(VoiceEvalRunResult.run_id == run_id)
            .order_by(rank.desc(), VoiceEvalRunResult.call_id.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )
    )
    calls = describe_calls(session, user.organization_id, [r.call_id for r in results])
    scores = _scores_by_call(session, run_id, [r.call_id for r in results])
    rows = [
        RunResultRow(
            call_id=r.call_id, status=r.status, passed=r.passed, finding_count=r.finding_count, error=r.error,
            channel=calls[r.call_id][0] if r.call_id in calls else None,
            customer_label=calls[r.call_id][1] if r.call_id in calls else r.call_id,
            rule_id=r.rule_id, rule_version=r.rule_version, prompt_hash=r.prompt_hash,
            judge_provider=r.judge_provider, judge_model=r.judge_model, turn_count=r.turn_count,
            findings=[Finding(**f) for f in r.findings] if r.findings is not None else None,
            metrics=scores.get(r.call_id, []),
            criteria=[CriterionOut(**c) for c in r.criteria] if r.criteria is not None else None,
        )
        for r in results
    ]
    return RunDetail(
        **_serialize_run(session, run).model_dump(),
        results=rows, metric_summary=metric_summary(session, run_id), current_page=page,
        per_page=per_page, total=total,
        last_page=math.ceil(total / per_page) if total else 1,
    )


@router.post("/calls/preview-batch")
def preview_calls(body: PreviewBatchRequest, session: SessionDep, user: UserDep) -> CallPreviews:
    """What each call would become as a case, for review. Nothing is saved."""
    return CallPreviews(items=[promotion.preview_call(session, user.organization_id, c) for c in body.call_ids])


@router.post("/calls/promote-batch")
def promote_calls(body: PromoteBatchRequest, session: SessionDep, user: UserDep) -> PromoteBatchResult:
    """Save calls as cases, each on its own: created, already a case, or failed with the reason."""
    return PromoteBatchResult(results=promotion.promote_batch(session, user.organization_id, body.items))


@router.post("/calls/{call_id}/promote")
def promote_call(call_id: str, session: SessionDep, user: UserDep) -> PromoteResult:
    """Make a test case from an evaluated call: its customer turns, linked back to the call."""
    try:
        row, created = promotion.promote_call(session, user.organization_id, call_id)
    except promotion.CallNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Call not found") from exc
    except SimulationValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return PromoteResult(created=created, scenario=scenario_to_out(row), replay_note=promotion.replay_note(row))


@router.get("/recordings/{call_id:path}")
def recording(call_id: str, session: SessionDep, user: UserDep) -> FileResponse:
    """Stream the call's recording for in-browser playback."""
    call = find_voice_call(session, user.organization_id, call_id)
    try:
        path = storage.resolve_audio(call.recording_path) if call and call.recording_path else None
    except AudioError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Recording not found")
    return FileResponse(path, media_type="audio/flac" if path.suffix == ".flac" else None)


@router.get("/{call_id:path}")
def show_voice_eval(call_id: str, session: SessionDep, user: UserDep) -> VoiceEvalDetail:
    """One call's summary, its transcript and the judge's verdict."""
    call = find_voice_call(session, user.organization_id, call_id)
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Call not found")

    row = session.scalars(
        select(VoiceEval)
        .where(VoiceEval.organization_id == user.organization_id, VoiceEval.call_id == call_id)
        .order_by(VoiceEval.id.desc())
    ).first()
    verdict = (row.judge_verdict or {}) if row else {}
    findings = verdict.get("errors") or []
    summary = (
        EvalSummary(
            evaluated=row.judge_ran_at is not None,
            passed=row.passed,
            error=row.error,
            evaluated_at=str(row.judge_ran_at) if row.judge_ran_at else None,
            finding_count=len(findings),
        )
        if row
        else EvalSummary()
    )
    return VoiceEvalDetail(
        call=CallDetail(
            call_id=call.call_id, channel=call.channel, direction=call.direction, status=call.status,
            duration_seconds=call.duration_seconds, started_at=call.started_at, ended_at=call.ended_at,
            caller_id=call.caller_id, business_caller_id=call.business_caller_id,
            customer_id=call.customer_id, has_recording=call.has_recording, **summary.model_dump(),
        ),
        transcript=(row.transcript if row else None) or [],
        transcript_model=row.transcript_model if row else None,
        transcript_provider=row.transcript_provider if row else None,
        judge_model=row.judge_model if row else None,
        judge_log_id=row.judge_log_id if row else None,
        judge_verdict=Verdict(
            passed=verdict.get("pass"), errors=[Finding(**f) for f in findings],
            criteria=[CriterionOut(**c) for c in verdict["criteria"]] if verdict.get("criteria") is not None else None,
        ),
    )
