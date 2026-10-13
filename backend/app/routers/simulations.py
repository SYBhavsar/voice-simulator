from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.database import get_session, get_session_factory
from app.deps import CurrentUser, get_current_user
from app.models import SimulationScenario, VoiceEvalRun
from app.schemas.simulation import (
    Comparison,
    ScenarioList,
    ScenarioOut,
    ScenarioPayload,
    SimCallDetail,
    SimulationAccepted,
    SimulationRunDetail,
    SimulationRunList,
    SimulationRunRequest,
    ToolCallSpec,
)
from app.services import simulation as svc

router = APIRouter(prefix="/api/v1/simulations", tags=["Simulation"])

SessionDep = Annotated[Session, Depends(get_session)]
FactoryDep = Annotated["sessionmaker[Session]", Depends(get_session_factory)]
UserDep = Annotated[CurrentUser, Depends(get_current_user)]


def _unprocessable(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


def _scenario_out(row: SimulationScenario) -> ScenarioOut:
    return ScenarioOut(
        id=row.id, key=row.key, title=row.title, persona=row.persona, goal=row.goal, user_script=row.user_script,
        expected_tool_calls=[ToolCallSpec(**t) for t in row.expected_tool_calls],
        forbidden_tool_calls=row.forbidden_tool_calls, adversarial=row.adversarial,
    )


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


@router.post("/runs")
def start_run(
    body: SimulationRunRequest, tasks: BackgroundTasks, session: SessionDep, factory: FactoryDep, user: UserDep
) -> SimulationAccepted:
    """Play the scenarios against the named agent version in the background."""
    try:
        run, rule, jobs = svc.start_simulation_run(
            session, user.organization_id, user.id, body.agent_version, body.trials, body.scenario_ids
        )
    except svc.SimulationValidationError as exc:
        raise _unprocessable(exc) from exc
    tasks.add_task(svc.execute_simulation_run, factory, user.organization_id, run.id, rule, body.agent_version, jobs)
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


@router.get("/calls/{call_id:path}")
def show_call(call_id: str, session: SessionDep, user: UserDep) -> SimCallDetail:
    detail = svc.call_detail(session, user.organization_id, call_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Simulated call not found")
    return detail
