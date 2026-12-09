from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import storage
from app.audio import AudioError
from app.database import get_session, get_session_factory
from app.deps import CurrentUser, get_current_user
from app.models import SimulatedCall, SimulationScenario, VoiceEvalRun
from app.schemas.simulation import (
    ApproveRequest,
    BuildComparison,
    BuildList,
    BuildOut,
    BuildSnapshotIn,
    CharacterList,
    CharacterOut,
    Comparison,
    DraftList,
    GenerateRequest,
    HumanReview,
    ImportResult,
    QuarantineRequest,
    RealCallsImported,
    RecordingList,
    RecordingOut,
    ReviewRequest,
    RunEstimate,
    ScenarioList,
    ScenarioOut,
    ScenarioPatch,
    ScenarioPayload,
    SimCallDetail,
    SimulationAccepted,
    SimulationRunDetail,
    SimulationRunList,
    SimulationRunRequest,
    SuiteList,
)
from app.services import build_comparison as builds
from app.services import builds as build_svc
from app.services import drafts, real_calls, suites
from app.services import human_review as review
from app.services import recordings as rec_svc
from app.services import simulation as svc
from app.services.voice_calls import gaf_call_recording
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


@router.post("/real-calls/import")
def import_real_calls(session: SessionDep, user: UserDep) -> RealCallsImported:
    """Add the calls kept in the real calls folder to the Calls list, each with a strict replay case."""
    try:
        return real_calls.import_real_calls(session, user.organization_id)
    except real_calls.RealCallsFolderError as exc:
        raise _unprocessable(exc) from exc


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


@router.get("/recordings")
def list_recordings(session: SessionDep, user: UserDep) -> RecordingList:
    rows = rec_svc.list_recordings(session, user.organization_id)
    return RecordingList(
        folder=str(rec_svc.recordings_folder()),
        recordings=[
            RecordingOut(
                id=r.id, scenario_key=r.scenario_key, agent_version=r.agent_version, label=r.label,
                recording_path=r.recording_path, placeholder_audio=r.placeholder_audio,
                duration_seconds=r.duration_seconds, has_turns=bool(r.turns), tool_call_count=len(r.tool_calls),
                source_file=r.source_file,
            )
            for r in rows
        ],
    )


@router.post("/recordings/import")
def import_recordings(session: SessionDep, user: UserDep) -> ImportResult:
    """Pick up the recordings and sidecar JSON files dropped in the recordings folder."""
    return rec_svc.import_recordings(session, user.organization_id)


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


@router.post("/runs")
def start_run(
    body: SimulationRunRequest, tasks: BackgroundTasks, session: SessionDep, factory: FactoryDep, user: UserDep
) -> SimulationAccepted:
    """Play the scenarios against the named agent version in the background."""
    try:
        run, rule, jobs = svc.start_simulation_run(
            session, user.organization_id, user.id, body.agent_version, body.trials, body.scenario_ids,
            body.input, body.max_concurrent, body.spend_cap, body.suite,
        )
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc
    tasks.add_task(
        svc.execute_simulation_run, factory, user.organization_id, run.id, rule, body.agent_version, jobs, body.input
    )
    return SimulationAccepted(
        run_id=run.id, call_count=len(jobs), message=f"{len(jobs)} simulated call(s) queued for {body.agent_version}"
    )


def _find_run(session: Session, user: CurrentUser, run_id: int) -> VoiceEvalRun:
    run = session.scalars(
        select(VoiceEvalRun).where(
            VoiceEvalRun.id == run_id, VoiceEvalRun.organization_id == user.organization_id,
            VoiceEvalRun.source == svc.SIMULATED,
        )
    ).first()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Simulation run not found")
    return run


@router.get("/runs")
def list_runs(session: SessionDep, user: UserDep) -> SimulationRunList:
    runs = session.scalars(
        select(VoiceEvalRun)
        .where(VoiceEvalRun.organization_id == user.organization_id, VoiceEvalRun.source == svc.SIMULATED)
        .order_by(VoiceEvalRun.id.desc())
        .limit(25)
    )
    return SimulationRunList(runs=[svc.serialize_run(session, r) for r in runs])


@router.get("/runs/{run_id}")
def show_run(run_id: int, session: SessionDep, user: UserDep) -> SimulationRunDetail:
    return svc.run_detail(session, _find_run(session, user, run_id))


@router.get("/compare")
def compare(
    session: SessionDep, user: UserDep,
    simulated_run_id: Annotated[int, Query()], production_run_id: Annotated[int, Query()],
) -> Comparison:
    """A simulated run beside a production run, metric by metric."""
    try:
        return svc.compare_runs(session, user.organization_id, simulated_run_id, production_run_id)
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc


@router.get("/builds")
def list_builds(session: SessionDep, user: UserDep) -> BuildList:
    """Every build label known: those with a pinned snapshot and those that only have runs."""
    return build_svc.list_builds(session, user.organization_id)


@router.get("/builds/{version}")
def show_build(
    version: Annotated[str, Path(min_length=1, max_length=64)], session: SessionDep, user: UserDep
) -> BuildOut:
    build = build_svc.get_build(session, user.organization_id, version)
    if build is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Build not found")
    return build


@router.put("/builds/{version}")
def pin_build(
    version: Annotated[str, Path(min_length=1, max_length=64)], body: BuildSnapshotIn, session: SessionDep,
    user: UserDep,
) -> BuildOut:
    """Pin what this build is. Runs started afterwards keep a copy; earlier runs are not changed."""
    return build_svc.pin_build(session, user.organization_id, version, body)


@router.get("/compare-builds")
def compare_builds(
    session: SessionDep, user: UserDep,
    baseline_run_id: Annotated[int, Query()], candidate_run_id: Annotated[int, Query()],
    max_regressions: Annotated[int, Query(ge=0)] = 0,
    min_pass_rate: Annotated[float, Query(ge=0, le=1)] = 0.0,
    override: bool = False,
    use_human: bool = True,
) -> BuildComparison:
    """Two builds over the same cases: per-case change, unmatched cases, deltas and the release gate."""
    try:
        return builds.compare_builds(
            session, user.organization_id, baseline_run_id, candidate_run_id,
            max_regressions=max_regressions, min_pass_rate=min_pass_rate, override=override,
            use_human=use_human,
        )
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc


@router.get("/estimate")
def estimate(
    session: SessionDep, user: UserDep,
    trials: Annotated[int, Query(ge=1, le=5)] = 3,
    max_concurrent: Annotated[int, Query(ge=1, le=10)] = 1,
    spend_cap: Annotated[float | None, Query(gt=0)] = None,
    scenario_ids: Annotated[list[int] | None, Query()] = None,
    suite: str | None = None,
) -> RunEstimate:
    """The calls, cost range and time a run would take, and whether a spend cap covers it."""
    try:
        return svc.estimate_run(session, user.organization_id, scenario_ids, trials, max_concurrent, spend_cap, suite)
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc


@router.put("/calls/{call_id:path}/review")
def review_call(call_id: str, body: ReviewRequest, session: SessionDep, user: UserDep) -> HumanReview:
    """Record a person's verdict on a scored call; it replaces any earlier one."""
    try:
        human = review.set_review(session, user.organization_id, call_id, body)
    except review.ReviewNotAllowedError as exc:
        raise _unprocessable(exc) from exc
    if human is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Simulated call not found")
    return human


@router.delete("/calls/{call_id:path}/review")
def clear_call_review(call_id: str, session: SessionDep, user: UserDep) -> SimCallDetail:
    if not review.clear_review(session, user.organization_id, call_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Simulated call not found")
    return show_call(call_id, session, user)


@router.get("/calls/{call_id:path}")
def show_call(call_id: str, session: SessionDep, user: UserDep) -> SimCallDetail:
    detail = svc.call_detail(session, user.organization_id, call_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Simulated call not found")
    return detail
