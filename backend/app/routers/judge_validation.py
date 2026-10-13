from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.database import get_session, get_session_factory
from app.deps import CurrentUser, get_current_user
from app.models import JudgeCalibration
from app.schemas.judge_validation import (
    CalibrationAccepted,
    CalibrationDetail,
    CalibrationList,
    CalibrationRequest,
    CalibrationSummary,
    GoldenCall,
    GoldenList,
    LabelPayload,
)
from app.services import judge_validation as svc

router = APIRouter(prefix="/api/v1/judge-validation", tags=["Judge Validation"])

SessionDep = Annotated[Session, Depends(get_session)]
FactoryDep = Annotated["sessionmaker[Session]", Depends(get_session_factory)]
UserDep = Annotated[CurrentUser, Depends(get_current_user)]


def _unprocessable(exc: svc.ValidationError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


def _summary(c: JudgeCalibration) -> CalibrationSummary:
    return CalibrationSummary(
        id=c.id, rule_id=c.rule_id, rule_version=c.rule_version, provider=c.provider, model=c.model,
        repeats=c.repeats, status=c.status, total_calls=c.total_calls, errored_calls=c.errored_calls,
        started_at=c.started_at, completed_at=c.completed_at,
    )


@router.get("/labels")
def list_labels(session: SessionDep, user: UserDep) -> GoldenList:
    grouped = svc.labels_by_call(session, user.organization_id)
    calls = [
        GoldenCall(
            call_id=call_id, labels={cid: row.passed for cid, row in rows.items()},
            labeled_by=next(iter(rows.values())).labeled_by, note=next(iter(rows.values())).note,
            updated_at=max((r.updated_at for r in rows.values() if r.updated_at), default=None),
        )
        for call_id, rows in grouped.items()
    ]
    return GoldenList(calls=calls, label_count=sum(len(c.labels) for c in calls))


@router.put("/labels/{call_id:path}")
def put_labels(call_id: str, body: LabelPayload, session: SessionDep, user: UserDep) -> GoldenList:
    try:
        svc.save_labels(session, user.organization_id, call_id, body.labels, user.name, body.note)
    except svc.ValidationError as exc:
        raise _unprocessable(exc) from exc
    return list_labels(session, user)


@router.delete("/labels/{call_id:path}")
def remove_labels(call_id: str, session: SessionDep, user: UserDep) -> GoldenList:
    if svc.delete_labels(session, user.organization_id, call_id) == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No labels for this call")
    return list_labels(session, user)


@router.post("/calibrations")
def start_calibration(
    body: CalibrationRequest, tasks: BackgroundTasks, session: SessionDep, factory: FactoryDep, user: UserDep
) -> CalibrationAccepted:
    """Re-judge every labelled call ``repeats`` times in the background and measure agreement."""
    try:
        calibration, rule = svc.start_calibration(session, user.organization_id, body.repeats)
    except svc.ValidationError as exc:
        raise _unprocessable(exc) from exc
    tasks.add_task(svc.execute_calibration, factory, user.organization_id, calibration.id, rule)
    return CalibrationAccepted(
        calibration_id=calibration.id, call_count=calibration.total_calls,
        message=f"{calibration.total_calls} labelled call(s) queued, {body.repeats} repeat(s) each",
    )


@router.get("/calibrations")
def list_calibrations(session: SessionDep, user: UserDep) -> CalibrationList:
    rows = session.scalars(
        select(JudgeCalibration)
        .where(JudgeCalibration.organization_id == user.organization_id)
        .order_by(JudgeCalibration.id.desc())
        .limit(25)
    )
    return CalibrationList(calibrations=[_summary(c) for c in rows])


@router.get("/calibrations/{calibration_id}")
def show_calibration(calibration_id: int, session: SessionDep, user: UserDep) -> CalibrationDetail:
    calibration = session.scalars(
        select(JudgeCalibration).where(
            JudgeCalibration.id == calibration_id, JudgeCalibration.organization_id == user.organization_id
        )
    ).first()
    if calibration is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Calibration not found")
    criteria, overall = svc.calibration_report(session, calibration)
    return CalibrationDetail(
        **_summary(calibration).model_dump(), criteria=criteria, overall=overall,
        min_labels=svc.MIN_LABELS, min_kappa=svc.MIN_KAPPA,
    )
