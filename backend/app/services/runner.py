"""Placing simulated calls: one call per chosen case, one after another, each through GAF as a user would call it.

A run only places the calls and keeps what happened. Nothing scores them yet: the point is that the call is made,
recorded and can be read back (what was said, which tools the agent used, the audio)."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.conversation import Conversation, Speaker
from app.gaf import reader
from app.gaf.db import get_gaf_session_factory
from app.models import SimulatedCall, SimulationScenario, VoiceEvalRun
from app.schemas.runs import (
    CallDetail,
    CallRow,
    CallTimeline,
    ConditionCheckOut,
    ErrorGroup,
    ExpectedTool,
    RunDetail,
    RunSummary,
    TimelineCall,
    TimelineEvent,
    TimelineMessage,
    ToolCall,
    Turn,
)
from app.services.run_errors import LABELS, classify_exception
from app.services.simulation import SimulationValidationError, _to_scenario
from app.services.voice_calls import gaf_org_id
from app.simulation.base import SimulationOutput
from app.simulation.factory import simulate
from app.simulation.stage import set_reporter

logger = logging.getLogger(__name__)

AGENT_VERSION = "agent-v1"
SIMULATED = "simulated"
TRIGGER = "simulation"
ACTIVE = ("running", "cancelling")
FINAL_STAGES = ("done", "errored", "skipped")
_START_LOCK = threading.Lock()  # one start at a time, so a double-click cannot slip past the "already running" check


class RunStateError(SimulationValidationError):
    """The run is not in a state that allows this (a run is already going, or the run has already ended)."""


class CallTimeout(TimeoutError):
    """A call ran past its time limit and was given up on."""


def call_id_for(run_id: int, key: str) -> str:
    return f"sim-{run_id}-{key}"


def call_timeout(settings: Settings, script_turns: int) -> float:
    """How long a call may take before it is given up on: the configured limit, or one that grows with its script."""
    if settings.sim_call_timeout_seconds > 0:
        return settings.sim_call_timeout_seconds
    return settings.sim_call_timeout_base_seconds + settings.sim_call_timeout_per_turn_seconds * script_turns


def _doc(row: SimulationScenario, conversation: Conversation | None = None, error: str | None = None) -> dict[str, Any]:
    """What a call keeps of its own. A call placed through GAF is GAF's, so what was said and the tool calls are read
    back from GAF when the call is shown. Only the times this side measured are kept, and only when they fit the whole
    call (``times_source`` says so); otherwise the call is shown on GAF's own stamps, in GAF's order."""
    extra = conversation.extra if conversation is not None else {}
    measured = extra.get("times_source") == "measured" and conversation is not None
    heard = (
        {s.value: [[t.start, t.end] for t in conversation.turns if t.speaker is s] for s in Speaker}
        if measured and conversation is not None else {}
    )
    return {
        "turn_times": heard,
        "times_source": extra.get("times_source"),
        "heard_windows": extra.get("heard_windows"),
        "expected_tool_calls": list(row.expected_tool_calls),
        "forbidden_tool_calls": list(row.forbidden_tool_calls),
        "end_reason": extra.get("end_reason"),
        "conditions_check": extra.get("conditions_check") or [],
        "error": error,
    }


def start_run(
    session: Session, org_id: int, user_id: int, scenario_ids: list[int] | None, suite: str | None
) -> tuple[VoiceEvalRun, list[int]]:
    """Open a run over the chosen cases. Every call gets its row now, queued, so the run shows all of them at once."""
    from app.services.simulation import resolve_selection  # noqa: PLC0415 - avoids a cycle at import time

    ids = resolve_selection(session, org_id, scenario_ids, suite)
    query = select(SimulationScenario).where(
        SimulationScenario.organization_id == org_id, SimulationScenario.draft.is_(False)
    ).order_by(SimulationScenario.id)
    if ids is not None:
        query = query.where(SimulationScenario.id.in_(ids))
    scenarios = list(session.scalars(query))
    if not scenarios:
        raise SimulationValidationError("No cases to call.")
    with _START_LOCK:
        going = session.scalars(
            select(VoiceEvalRun).where(
                VoiceEvalRun.organization_id == org_id, VoiceEvalRun.source == SIMULATED,
                VoiceEvalRun.status.in_(ACTIVE),
            )
        ).first()
        if going is not None:
            raise RunStateError(f"Run #{going.id} is still going. Wait for it to finish or stop it first.")
        now = datetime.now(UTC)
        run = VoiceEvalRun(
            organization_id=org_id, triggered_by=user_id, trigger=TRIGGER, source=SIMULATED,
            agent_version=AGENT_VERSION, status="running", started_at=now, total_calls=len(scenarios),
            created_at=now, updated_at=now,
        )
        session.add(run)
        session.flush()
        for s in scenarios:
            session.add(SimulatedCall(
                organization_id=org_id, run_id=run.id, call_id=call_id_for(run.id, s.key), scenario_id=s.id,
                scenario_key=s.key, scenario_title=s.title, trial=1, agent_version=AGENT_VERSION, stage="queued",
                conversation=_doc(s), created_at=now,
            ))
        session.commit()
    return run, [s.id for s in scenarios]


def _set_stage(factory: sessionmaker[Session], call_id: str, stage: str, **fields: Any) -> None:
    """Record the call's stage. Never raises: following a call's progress must not break the call. A stage report
    arriving late from a call already given up on does not overwrite its final stage."""
    try:
        with factory() as session:
            query = update(SimulatedCall).where(SimulatedCall.call_id == call_id)
            if stage not in FINAL_STAGES:
                query = query.where(SimulatedCall.stage.notin_(FINAL_STAGES))
            session.execute(query.values(stage=stage, **fields))
            session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not record stage %s for %s: %s", stage, call_id, exc)


def _with_timeout(work: Callable[[], SimulationOutput], seconds: float) -> SimulationOutput:
    """Run ``work`` and stop waiting for it after ``seconds``, so a hung call cannot hold the run forever. The call
    itself cannot be killed; it ends on its own limits (a live call is cut off after ``live_max_call_seconds``)."""
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(work)
    try:
        return future.result(timeout=seconds)
    except FuturesTimeout as exc:
        if future.done():  # the call itself raised a timeout
            raise
        raise CallTimeout(f"Timed out: no result after {seconds:g} s") from exc
    finally:
        pool.shutdown(wait=False)


def _stopped(session: Session, run_id: int) -> bool:
    session.expire_all()
    return session.scalar(select(VoiceEvalRun.status).where(VoiceEvalRun.id == run_id)) in ("cancelling", "cancelled")


def _play(factory: sessionmaker[Session], run_id: int, scenario_id: int) -> None:
    settings = get_settings()
    began = time.monotonic()
    with factory() as session:
        row = session.get(SimulationScenario, scenario_id)
        if row is None:
            return
        call_id = call_id_for(run_id, row.key)
        if _stopped(session, run_id):
            _set_stage(factory, call_id, "skipped", error_class="cancelled")
            return
        _set_stage(factory, call_id, "calling")
        scenario = _to_scenario(row)

        def place() -> SimulationOutput:
            set_reporter(lambda stage: _set_stage(factory, call_id, stage))
            return simulate(
                settings.simulator_provider, scenario=scenario, scenario_id=str(row.id), call_id=call_id,
                agent_version=AGENT_VERSION, trial=1,
            )

        try:
            output = _with_timeout(place, call_timeout(settings, len(row.user_script)))
            conversation = output.conversation
            fields: dict[str, Any] = {
                "gaf_call_id": conversation.extra.get("gaf_call_id"), "duration_seconds": conversation.duration_seconds,
                "conversation": _doc(row, conversation),
            }
            _set_stage(factory, call_id, "done", elapsed_seconds=round(time.monotonic() - began, 2), **fields)
        except Exception as exc:  # noqa: BLE001 - whatever went wrong is this call's error, not the run's
            logger.warning("Run %d: %s failed: %s", run_id, call_id, exc)
            message = str(exc) if isinstance(exc, CallTimeout) else f"Simulation failed: {exc}"
            _set_stage(
                factory, call_id, "errored", error_class=classify_exception(exc, False),
                elapsed_seconds=round(time.monotonic() - began, 2), conversation=_doc(row, None, message),
            )


def execute_run(factory: sessionmaker[Session], run_id: int, scenario_ids: list[int]) -> None:
    """Place each call in turn, then close the run. However the loop ends, the run never stays ``running``."""
    try:
        for scenario_id in scenario_ids:
            _play(factory, run_id, scenario_id)
    except Exception:  # noqa: BLE001
        logger.exception("Run %d stopped unexpectedly", run_id)
    finally:
        with factory() as session:
            run = session.get(VoiceEvalRun, run_id)
            if run is not None:
                stopping = run.status in ("cancelling", "cancelled")
                run.status = "cancelled" if stopping else "completed"
                run.completed_at = datetime.now(UTC)
                session.commit()


def cancel_run(session: Session, run: VoiceEvalRun) -> VoiceEvalRun:
    """Ask a running run to stop: calls not yet placed are skipped, the one on the line finishes."""
    if run.status not in ACTIVE:
        raise RunStateError(f"Run #{run.id} is not running, so there is nothing to stop.")
    run.status = "cancelling"
    session.commit()
    return run


def mark_orphaned_runs(factory: sessionmaker[Session]) -> int:
    """A run still marked running when the server starts lost its worker with the old process: mark it interrupted."""
    with factory() as session:
        runs = list(session.scalars(select(VoiceEvalRun).where(
            VoiceEvalRun.source == SIMULATED, VoiceEvalRun.status.in_(ACTIVE)
        )))
        for run in runs:
            run.status, run.completed_at = "interrupted", datetime.now(UTC)
        session.commit()
        return len(runs)


def _stage(call: SimulatedCall) -> str:
    """Calls from before this flow ended as ``scored``; they are simply done."""
    return "done" if call.stage == "scored" else call.stage


def _row(call: SimulatedCall) -> CallRow:
    error = (call.conversation or {}).get("error")
    return CallRow(
        call_id=call.call_id, scenario_key=call.scenario_key, scenario_title=call.scenario_title, stage=_stage(call),
        error=error, error_class=call.error_class, error_label=LABELS.get(call.error_class or "", None),
        elapsed_seconds=call.elapsed_seconds,
    )


def summary(run: VoiceEvalRun) -> RunSummary:
    return RunSummary(
        id=run.id, status=run.status, started_at=run.started_at, completed_at=run.completed_at,
        total_calls=run.total_calls,
    )


def run_detail(session: Session, run: VoiceEvalRun) -> RunDetail:
    calls = list(session.scalars(select(SimulatedCall).where(SimulatedCall.run_id == run.id).order_by(SimulatedCall.id)))
    groups: dict[str, int] = {}
    for c in calls:
        if c.stage == "errored" and c.error_class:
            groups[c.error_class] = groups.get(c.error_class, 0) + 1
    return RunDetail(
        **summary(run).model_dump(), calls=[_row(c) for c in calls],
        error_groups=[
            ErrorGroup(error_class=cls, label=LABELS.get(cls, cls), count=n)
            for cls, n in sorted(groups.items(), key=lambda kv: -kv[1])
        ],
    )


def _content(call: SimulatedCall) -> tuple[list[Turn], list[ToolCall], bool, str]:
    """What was said, the tool calls, whether there is a recording and which clock the times are on, read from GAF (the
    call is GAF's). The lines are in GAF's order, which is the order they were said. A call GAF cannot give back (it is
    down, or no longer has it) shows empty rather than taking the page down with it."""
    if not call.gaf_call_id:
        return [], [], False, "gaf"
    try:
        with get_gaf_session_factory()() as gaf:
            recorded = reader.to_conversation(gaf, gaf_org_id(), call.gaf_call_id)
            gaf_call = reader.get_call(gaf, gaf_org_id(), call.gaf_call_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("GAF call %s could not be read for %s: %s", call.gaf_call_id, call.call_id, exc)
        return [], [], False, "gaf"
    if recorded is None:
        return [], [], False, "gaf"
    doc = call.conversation or {}
    heard = doc.get("turn_times") or {}
    on_heard = doc.get("times_source") == "measured" and all(
        len(heard.get(sp.value) or []) == sum(1 for t in recorded.turns if t.speaker is sp) for sp in Speaker
    )
    seen = {sp.value: 0 for sp in Speaker}
    turns: list[Turn] = []
    for n, t in enumerate(recorded.turns, start=1):
        start, end = (heard[t.speaker.value][seen[t.speaker.value]] if on_heard else (t.start, t.end))
        seen[t.speaker.value] += 1
        turns.append(Turn(index=n, speaker=t.speaker.value, text=t.text, start=start, end=end))
    tools = [ToolCall(name=c.name, arguments=dict(c.arguments), at=c.at) for c in recorded.tool_calls]
    return turns, tools, bool(gaf_call and reader.recording_location(gaf_call)), "measured" if on_heard else "gaf"


# Why a call ended, as who ended it: the caller hung up, the agent did, or the call ran into a limit.
ENDED_BY = {
    "goal_reached": "caller", "agent_ended": "agent", "max_length": "time limit", "stuck": "silence",
    "replay_finished": "replay", "error": "error",
}


def call_detail(session: Session, org_id: int, call_id: str) -> CallDetail | None:
    call = session.scalars(
        select(SimulatedCall).where(SimulatedCall.organization_id == org_id, SimulatedCall.call_id == call_id)
    ).first()
    if call is None:
        return None
    scenario = session.get(SimulationScenario, call.scenario_id) if call.scenario_id else None
    doc = call.conversation or {}
    turns, tools, has_recording, times_source = _content(call)
    return CallDetail(
        call_id=call.call_id, run_id=call.run_id, scenario_id=call.scenario_id, scenario_key=call.scenario_key,
        scenario_title=call.scenario_title, persona=scenario.persona if scenario else None,
        goal=scenario.goal if scenario else None, expected_behaviour=scenario.expected_behaviour if scenario else None,
        stage=_stage(call), error=doc.get("error"), error_class=call.error_class,
        error_label=LABELS.get(call.error_class or "", None), duration_seconds=call.duration_seconds,
        end_reason=doc.get("end_reason"), ended_by=ENDED_BY.get(doc.get("end_reason") or ""),
        times_source=times_source, has_recording=has_recording, turns=turns, tool_calls=tools,
        expected_tool_calls=[
            ExpectedTool(name=e["name"], arguments=dict(e.get("arguments") or {}))
            for e in doc.get("expected_tool_calls", [])
        ],
        forbidden_tool_calls=list(doc.get("forbidden_tool_calls", [])),
        conditions_check=[ConditionCheckOut(**c) for c in doc.get("conditions_check") or []],
    )


def call_timeline(
    session: Session, org_id: int, call_id: str, recording_url: str, peaks_url: str
) -> CallTimeline | None:
    """The call as GAF's own call-log page shows it: its summary, every logged event and every spoken line, each with
    its position on the recording. GAF being down, or no longer having the call, shows an empty timeline."""
    call = session.scalars(
        select(SimulatedCall).where(SimulatedCall.organization_id == org_id, SimulatedCall.call_id == call_id)
    ).first()
    if call is None:
        return None
    gaf_id = call.gaf_call_id
    summary = TimelineCall(call_id=gaf_id or call.call_id)
    events: list[TimelineEvent] = []
    lines: list[TimelineMessage] = []
    if gaf_id:
        try:
            with get_gaf_session_factory()() as gaf:
                gaf_call = reader.get_call(gaf, gaf_org_id(), gaf_id)
                logged = reader.logged_events(gaf, gaf_org_id(), gaf_id)
                spoken = reader.logged_lines(gaf, gaf_org_id(), gaf_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("GAF timeline of %s could not be read for %s: %s", gaf_id, call.call_id, exc)
        else:
            if gaf_call is not None:
                summary = TimelineCall(
                    call_id=gaf_call.call_id, channel=gaf_call.channel, direction=gaf_call.direction,
                    status=gaf_call.status, duration_seconds=gaf_call.duration_seconds, started_at=gaf_call.started_at,
                    ended_at=gaf_call.ended_at,
                    recording_url=recording_url if reader.recording_location(gaf_call) else None,
                    peaks_url=peaks_url if reader.recording_location(gaf_call) else None,
                )
            events = [TimelineEvent(
                id=e.id, event_type=e.event_type, data=e.data, correlation_id=e.correlation_id,
                occurred_at=e.occurred_at, offset_ms=e.offset_ms,
            ) for e in logged]
            lines = [TimelineMessage(
                id=m.id, role=m.role, content=m.content, occurred_at=m.occurred_at, offset_ms=m.offset_ms
            ) for m in spoken]
    return CallTimeline(call=summary, events=events, transcript=lines)
