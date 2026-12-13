from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app import storage
from app.audio import AudioError
from app.database import get_session
from app.deps import CurrentUser, get_current_user
from app.schemas.simulation import (
    CallPreviews,
    PreviewBatchRequest,
    PromoteBatchRequest,
    PromoteBatchResult,
    PromoteResult,
)
from app.schemas.voice_eval import CallPage
from app.services import promotion
from app.services.simulation import SimulationValidationError, scenario_to_out
from app.services.voice_calls import RESULTS, find_voice_call, list_voice_calls

router = APIRouter(prefix="/api/v1/voice-evals", tags=["Voice Eval"])

SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[CurrentUser, Depends(get_current_user)]


def _check_result(result: str | None) -> None:
    if result is not None and result not in RESULTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"result must be one of {list(RESULTS)}")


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
    return data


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
