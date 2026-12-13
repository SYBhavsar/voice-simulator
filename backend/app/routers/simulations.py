from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import storage
from app.audio import AudioError, speaker_peaks
from app.database import get_session, get_session_factory
from app.deps import CurrentUser, get_current_user
from app.gaf import reader
from app.gaf.db import GafNotConfigured, get_gaf_session_factory
from app.models import SimulatedCall, SimulationScenario, VoiceEvalRun
from app.schemas.runs import (
    CallDetail,
    CallTimeline,
    Preflight,
    RunAccepted,
    RunDetail,
    RunList,
    RunRequest,
    SpeakerPeaksOut,
)
from app.schemas.simulation import (
    ApproveRequest,
    CaseCheck,
    CharacterList,
    CharacterOut,
    DraftList,
    GeneratedCases,
    GeneratePreviewRequest,
    GenerateRequest,
    QuarantineRequest,
    ScenarioBatch,
    ScenarioList,
    ScenarioOut,
    ScenarioPatch,
    ScenarioPayload,
    SuiteList,
    ToolList,
)
from app.services import drafts, preflight, runner, suites
from app.services import simulation as svc
from app.services.voice_calls import gaf_call_recording, gaf_org_id
from app.simulation.characters import CHARACTERS
from app.simulation.generator import GenerationError

router = APIRouter(prefix="/api/v1/simulations", tags=["Simulation"])

SessionDep = Annotated[Session, Depends(get_session)]
FactoryDep = Annotated["sessionmaker[Session]", Depends(get_session_factory)]
UserDep = Annotated[CurrentUser, Depends(get_current_user)]


def _unprocessable(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


def _scenario_out(row: SimulationScenario) -> ScenarioOut:
    return svc.scenario_to_out(row)


@router.get("/scenarios/{scenario_id}/turns/{number}/audio")
def customer_turn_audio(scenario_id: int, number: int, session: SessionDep, user: UserDep) -> FileResponse:
    """The customer's real audio for one turn of a case made from a real call (turns count from 1)."""
    row = session.scalars(
        select(SimulationScenario).where(
            SimulationScenario.id == scenario_id, SimulationScenario.organization_id == user.organization_id
        )
    ).first()
    turns = row.customer_turns if row is not None else []
    clip = turns[number - 1].get("clip") if 1 <= number <= len(turns) else None
    path = storage.real_clip(clip) if clip else None
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Audio not found")
    return FileResponse(path, media_type="audio/flac")


@router.get("/characters")
def list_characters() -> CharacterList:
    return CharacterList(characters=[CharacterOut(id=c.id, name=c.name, description=c.description) for c in CHARACTERS])


@router.get("/suites")
def list_suites(session: SessionDep, user: UserDep) -> SuiteList:
    return suites.list_suites(session, user.organization_id)


@router.get("/scenarios")
def list_scenarios(session: SessionDep, user: UserDep) -> ScenarioList:
    rows = session.scalars(
        select(SimulationScenario)
        .where(SimulationScenario.organization_id == user.organization_id, SimulationScenario.draft.is_(False))
        .order_by(SimulationScenario.id)
    )
    return ScenarioList(scenarios=[_scenario_out(r) for r in rows])


@router.get("/drafts")
def list_drafts(session: SessionDep, user: UserDep) -> DraftList:
    return DraftList(drafts=[drafts.draft_to_out(r) for r in drafts.list_drafts(session, user.organization_id)])


@router.post("/drafts/generate")
def generate_drafts(body: GenerateRequest, session: SessionDep, user: UserDep) -> DraftList:
    """Draft cases from an agent prompt, a knowledge-base article or a description. They wait for approval."""
    try:
        rows = drafts.create_drafts(session, user.organization_id, body)
    except GenerationError as exc:
        raise _unprocessable(exc) from exc
    return DraftList(drafts=[drafts.draft_to_out(r) for r in rows])


@router.post("/drafts/approve")
def approve_drafts(body: ApproveRequest, session: SessionDep, user: UserDep) -> ScenarioList:
    """Keep several drafts as cases, all or none."""
    try:
        rows = drafts.approve_drafts(session, user.organization_id, body.ids)
    except drafts.DraftNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ScenarioList(scenarios=[_scenario_out(r) for r in rows])


@router.post("/drafts/{draft_id}/approve")
def approve_draft(draft_id: int, session: SessionDep, user: UserDep) -> ScenarioOut:
    try:
        return _scenario_out(drafts.approve_drafts(session, user.organization_id, [draft_id])[0])
    except drafts.DraftNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.delete("/drafts/{draft_id}")
def discard_draft(draft_id: int, session: SessionDep, user: UserDep) -> DraftList:
    """Throw a draft away. Only drafts: a case that was kept is removed with the case routes."""
    try:
        drafts.discard_draft(session, user.organization_id, draft_id)
    except drafts.DraftNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return list_drafts(session, user)


@router.get("/scenarios/check")
def check_scenario_name(key: str, session: SessionDep, user: UserDep, title: str = "") -> CaseCheck:
    """Whether a key or title is already a case's, so a form can say so before Save."""
    return svc.case_name_check(session, user.organization_id, key, title)


@router.post("/scenarios/batch")
def create_scenarios(body: ScenarioBatch, session: SessionDep, user: UserDep) -> ScenarioList:
    """Save reviewed cases all or none. Cases made from text or a form may have no tool expectations."""
    try:
        rows = svc.create_scenarios(session, user.organization_id, body.scenarios)
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc
    return ScenarioList(scenarios=[_scenario_out(r) for r in rows])


@router.get("/tools")
def list_tools(user: UserDep, call_id: str | None = None) -> ToolList:
    """Tool names to pick from: those one call used, or every tool seen in the voice call logs."""
    try:
        with get_gaf_session_factory()() as gaf:
            names = reader.tool_names(gaf, gaf_org_id(), call_id)
    except GafNotConfigured:
        names = []
    return ToolList(tools=names, scope="call" if call_id else "logs")


@router.post("/generate-preview")
def generate_preview(body: GeneratePreviewRequest, session: SessionDep, user: UserDep) -> GeneratedCases:
    """Cases from pasted text for review. Nothing is saved."""
    try:
        return drafts.preview_drafts(session, user.organization_id, body)
    except GenerationError as exc:
        raise _unprocessable(exc) from exc


@router.post("/scenarios")
def create_scenario(payload: ScenarioPayload, session: SessionDep, user: UserDep) -> ScenarioOut:
    try:
        return _scenario_out(svc.create_scenario(session, user.organization_id, payload))
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc


@router.patch("/scenarios/{scenario_id}")
def edit_scenario(scenario_id: int, body: ScenarioPatch, session: SessionDep, user: UserDep) -> ScenarioOut:
    """Change a scenario's line conditions and mocked tools. Calls that already ran keep their own copy."""
    try:
        row = svc.update_scenario(session, user.organization_id, scenario_id, body)
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Scenario not found")
    return _scenario_out(row)


@router.post("/scenarios/{scenario_id}/quarantine")
def quarantine_scenario(
    scenario_id: int, body: QuarantineRequest, session: SessionDep, user: UserDep
) -> ScenarioOut:
    """Leave a flaky case out of the release check (or put it back). It still runs and shows its result."""
    row = session.scalars(
        select(SimulationScenario).where(
            SimulationScenario.id == scenario_id, SimulationScenario.organization_id == user.organization_id,
            SimulationScenario.draft.is_(False),
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Scenario not found")
    row.quarantined = body.quarantined
    session.commit()
    return _scenario_out(row)


@router.delete("/scenarios/{scenario_id}")
def delete_scenario(scenario_id: int, session: SessionDep, user: UserDep) -> ScenarioList:
    row = session.scalars(
        select(SimulationScenario).where(
            SimulationScenario.id == scenario_id, SimulationScenario.organization_id == user.organization_id,
            SimulationScenario.draft.is_(False),
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Scenario not found")
    session.delete(row)
    session.commit()
    return list_scenarios(session, user)


@router.get("/audio/{call_id:path}")
def call_audio(call_id: str, session: SessionDep, user: UserDep) -> FileResponse:
    """Stream a simulated call's recording for playback."""
    call = session.scalars(
        select(SimulatedCall).where(
            SimulatedCall.organization_id == user.organization_id, SimulatedCall.call_id == call_id
        )
    ).first()
    recording = call.recording_path if call else None
    if call and call.gaf_call_id:  # GAF's own file, read where it is
        recording = gaf_call_recording(call.gaf_call_id)
    try:
        path = storage.resolve_audio(recording) if recording else None
    except AudioError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Recording not found")
    return FileResponse(path, media_type="audio/flac" if path.suffix == ".flac" else None)



@router.get("/preflight")
def run_preflight(user: UserDep) -> Preflight:
    """Whether a call can be placed at all: the GAF token and socket and the Gemini key, each named."""
    return preflight.run_preflight()


@router.post("/runs")
def start_run(
    body: RunRequest, tasks: BackgroundTasks, session: SessionDep, factory: FactoryDep, user: UserDep
) -> RunAccepted:
    """Place a call for each chosen case, one after another, in the background."""
    checks = preflight.run_preflight()
    if not checks.ok:
        failed = ", ".join(c.name for c in checks.checks if not c.ok)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Not ready to place calls: {failed}.")
    try:
        run, ids = runner.start_run(session, user.organization_id, user.id, body.scenario_ids, body.suite)
    except runner.RunStateError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc
    tasks.add_task(runner.execute_run, factory, run.id, ids)
    return RunAccepted(run_id=run.id, call_count=len(ids), message=f"{len(ids)} call(s) queued")


def _find_run(session: Session, user: CurrentUser, run_id: int) -> VoiceEvalRun:
    run = session.get(VoiceEvalRun, run_id)
    if run is None or run.organization_id != user.organization_id or run.source != runner.SIMULATED:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Run not found")
    return run


@router.get("/runs")
def list_runs(session: SessionDep, user: UserDep) -> RunList:
    rows = session.scalars(
        select(VoiceEvalRun).where(
            VoiceEvalRun.organization_id == user.organization_id, VoiceEvalRun.source == runner.SIMULATED
        ).order_by(VoiceEvalRun.id.desc()).limit(50)
    )
    return RunList(runs=[runner.summary(r) for r in rows])


@router.get("/runs/{run_id}")
def show_run(run_id: int, session: SessionDep, user: UserDep) -> RunDetail:
    return runner.run_detail(session, _find_run(session, user, run_id))


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, session: SessionDep, user: UserDep) -> RunDetail:
    """Stop a run: calls not yet placed are skipped, and the call on the line finishes."""
    run = _find_run(session, user, run_id)
    try:
        runner.cancel_run(session, run)
    except runner.RunStateError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return runner.run_detail(session, run)


@router.get("/calls/{call_id}/timeline")
def show_call_timeline(call_id: str, session: SessionDep, user: UserDep) -> CallTimeline:
    """The call as GAF's own call-log page shows it: summary, every logged event and every spoken line."""
    base = f"{router.prefix}/audio/{quote(call_id, safe='')}"
    timeline = runner.call_timeline(
        session, user.organization_id, call_id, base, f"{router.prefix}/calls/{quote(call_id, safe='')}/peaks"
    )
    if timeline is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Call not found")
    return timeline


@router.get("/calls/{call_id}/peaks")
def show_call_peaks(
    call_id: str, session: SessionDep, user: UserDep, buckets: Annotated[int, Query(ge=50, le=5000)] = 2000
) -> SpeakerPeaksOut:
    """How loud the customer and the agent each are over the call, from the recording's own per-speaker tracks."""
    call = session.scalars(
        select(SimulatedCall).where(
            SimulatedCall.organization_id == user.organization_id, SimulatedCall.call_id == call_id
        )
    ).first()
    recording = gaf_call_recording(call.gaf_call_id) if call and call.gaf_call_id else None
    path = storage.resolve(recording) if recording else None
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Recording not found")
    try:
        peaks = speaker_peaks(path, buckets)
    except AudioError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if peaks is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="This recording holds one mixed track")
    return SpeakerPeaksOut(seconds=peaks.seconds, customer=peaks.customer, agent=peaks.agent)


@router.get("/calls/{call_id:path}")
def show_call(call_id: str, session: SessionDep, user: UserDep) -> CallDetail:
    detail = runner.call_detail(session, user.organization_id, call_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Call not found")
    return detail
