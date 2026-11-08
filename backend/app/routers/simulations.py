from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import storage
from app.database import get_session, get_session_factory
from app.deps import CurrentUser, get_current_user
from app.models import SimulatedCall, SimulationScenario, VoiceEvalRun
from app.schemas.simulation import (
    BuildComparison,
    CharacterList,
    CharacterOut,
    Comparison,
    ImportResult,
    QuarantineRequest,
    RecordingList,
    RecordingOut,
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
)
from app.services import build_comparison as builds
from app.services import recordings as rec_svc
from app.services import simulation as svc
from app.simulation.characters import CHARACTERS

router = APIRouter(prefix="/api/v1/simulations", tags=["Simulation"])

SessionDep = Annotated[Session, Depends(get_session)]
FactoryDep = Annotated["sessionmaker[Session]", Depends(get_session_factory)]
UserDep = Annotated[CurrentUser, Depends(get_current_user)]


def _unprocessable(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


def _scenario_out(row: SimulationScenario) -> ScenarioOut:
    return svc.scenario_to_out(row)


@router.get("/characters")
def list_characters() -> CharacterList:
    return CharacterList(characters=[CharacterOut(id=c.id, name=c.name, description=c.description) for c in CHARACTERS])


@router.get("/scenarios")
def list_scenarios(session: SessionDep, user: UserDep) -> ScenarioList:
    rows = session.scalars(
        select(SimulationScenario)
        .where(SimulationScenario.organization_id == user.organization_id)
        .order_by(SimulationScenario.id)
    )
    return ScenarioList(scenarios=[_scenario_out(r) for r in rows])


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
            SimulationScenario.id == scenario_id, SimulationScenario.organization_id == user.organization_id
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
            SimulationScenario.id == scenario_id, SimulationScenario.organization_id == user.organization_id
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
    path = storage.resolve(call.recording_path) if call and call.recording_path else None
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Recording not found")
    return FileResponse(path)


@router.post("/runs")
def start_run(
    body: SimulationRunRequest, tasks: BackgroundTasks, session: SessionDep, factory: FactoryDep, user: UserDep
) -> SimulationAccepted:
    """Play the scenarios against the named agent version in the background."""
    try:
        run, rule, jobs = svc.start_simulation_run(
            session, user.organization_id, user.id, body.agent_version, body.trials, body.scenario_ids,
            body.input, body.max_concurrent, body.spend_cap,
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


@router.get("/compare-builds")
def compare_builds(
    session: SessionDep, user: UserDep,
    baseline_run_id: Annotated[int, Query()], candidate_run_id: Annotated[int, Query()],
    max_regressions: Annotated[int, Query(ge=0)] = 0,
    min_pass_rate: Annotated[float, Query(ge=0, le=1)] = 0.0,
    override: bool = False,
) -> BuildComparison:
    """Two builds over the same cases: per-case change, unmatched cases, deltas and the release gate."""
    try:
        return builds.compare_builds(
            session, user.organization_id, baseline_run_id, candidate_run_id,
            max_regressions=max_regressions, min_pass_rate=min_pass_rate, override=override,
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
) -> RunEstimate:
    """The calls, cost range and time a run would take, and whether a spend cap covers it."""
    return svc.estimate_run(session, user.organization_id, scenario_ids, trials, max_concurrent, spend_cap)


@router.get("/calls/{call_id:path}")
def show_call(call_id: str, session: SessionDep, user: UserDep) -> SimCallDetail:
    detail = svc.call_detail(session, user.organization_id, call_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Simulated call not found")
    return detail
