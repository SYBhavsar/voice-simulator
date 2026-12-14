"""The GAF simulator: the caller dials GAF's voice WebSocket as a user, exactly as a person in the playground would.

Everything about the call is GAF's: it creates and stores the call, its transcript, its tool and latency events and
its recording. This module only places the call (a Gemini Live caller, or the original customer's clips for a replay)
and then reads the result back from GAF by the call id GAF gave it. Nothing is written to GAF.

GAF's socket carries PCM audio only, so the words and tool calls come from GAF's database once it has finalised the
call. The turn times come from what this side actually heard, laid over those words only when they fit the whole call.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, replace
from pathlib import Path
from urllib.parse import quote, urlencode

from app.config import Settings, get_settings
from app.conversation import Conversation, Source, Speaker, Turn
from app.gaf import reader
from app.gaf.db import get_gaf_session_factory
from app.simulation.base import Scenario, SimulationError, SimulationOutput
from app.simulation.checks import behavior_checks
from app.simulation.live import AgentLine, measured_times, plan_for, run_call
from app.simulation.stage import report

CHANNEL_PREFIX = "simulator_"  # marks simulated chats in GAF (chat_sessions.recipient_id)
POLL_SECONDS = 1.0


def channel_id_for(scenario: Scenario) -> str:
    """A fresh GAF conversation key per call, so a call never continues an earlier chat or inherits its history."""
    return f"{CHANNEL_PREFIX}{scenario.key}_{uuid.uuid4().hex[:10]}"


def agent_line(settings: Settings, channel_id: str) -> AgentLine:
    if not settings.gaf_token:
        raise SimulationError("GAF_TOKEN is not set; the simulator calls GAF as a user and needs that user's token")
    query = urlencode({"token": settings.gaf_token, "channel_id": channel_id}, quote_via=quote)
    return AgentLine(url=f"{settings.gaf_ws_url}?{query}", shown=f"{settings.gaf_ws_url} (channel {channel_id})")


def _wait_until_finalised(settings: Settings, call_id: str) -> reader.GafCall:
    """GAF closes the call and attaches the recording after the socket drops; wait for both."""
    deadline = time.monotonic() + settings.gaf_finalize_seconds
    with get_gaf_session_factory()() as gaf:
        while True:
            gaf.expire_all()
            call = reader.get_call(gaf, settings.gaf_org_id, call_id)
            if call is not None and call.ended_at is not None and call.recording_path:
                return call
            if time.monotonic() >= deadline:
                raise SimulationError(
                    f"GAF did not finish saving call {call_id} within {settings.gaf_finalize_seconds:g} s"
                )
            time.sleep(POLL_SECONDS)
            gaf.rollback()  # end the read snapshot so the next look sees what GAF has written since


MEASURED, GAF_STAMPS = "measured", "gaf"


def _with_measured_times(
    turns: tuple[Turn, ...], agent_windows: list[tuple[float, float]], caller_windows: list[tuple[float, float]]
) -> tuple[tuple[Turn, ...], str]:
    """GAF stamps a line to the second when it saves it, and its order is the order the lines were said. The stretches
    this side heard are laid over those lines only when they fit the whole call: each side's count matches its lines,
    one for one, and the heard times keep GAF's order. Otherwise every line keeps GAF's stamp. It is one clock or the
    other for the whole call, never a mix, and the lines are never re-sorted: GAF's order is the call's order.
    Returns the lines and which clock they are on."""
    agent = [i for i, t in enumerate(turns) if t.speaker is Speaker.AGENT]
    caller = [i for i, t in enumerate(turns) if t.speaker is Speaker.CUSTOMER]
    if len(agent) != len(agent_windows) or len(caller) != len(caller_windows):
        return turns, GAF_STAMPS
    timed = list(turns)
    for indexes, windows in ((agent, agent_windows), (caller, caller_windows)):
        for i, (start, end) in zip(indexes, windows, strict=True):
            timed[i] = replace(timed[i], start=round(start, 2), end=round(end, 2))
    if any(later.start < earlier.start for earlier, later in zip(timed, timed[1:], strict=False)):
        return turns, GAF_STAMPS  # the heard times disagree with GAF's order, so they are not trusted
    return tuple(timed), MEASURED


def gaf_simulator(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
    """Place the call through GAF and return what GAF recorded of it."""
    settings = get_settings()
    if not settings.gaf_org_id:
        raise SimulationError("GAF_ORG_ID is not set; it says whose calls to read back")
    channel_id = channel_id_for(scenario)
    plan = plan_for(scenario, agent_version, trial)
    call = run_call(scenario, settings, plan, agent_line(settings, channel_id))
    if not call.agent_call_id:
        raise SimulationError("GAF did not say which call this is, so its record cannot be found")

    report("recording")  # the call is over; GAF is saving it
    gaf_call = _wait_until_finalised(settings, call.agent_call_id)
    with get_gaf_session_factory()() as gaf:
        recorded = reader.to_conversation(gaf, settings.gaf_org_id, call.agent_call_id)
    if recorded is None:  # the call row was just seen, so this is a race with GAF's own cleanup
        raise SimulationError(f"GAF has no record of call {call.agent_call_id}")
    recording = reader.resolve_recording(gaf_call)
    if recording is None:
        raise SimulationError(f"GAF's recording of call {call.agent_call_id} is not under GAF_STORAGE_DIR")

    agent_windows, caller_windows = measured_times(call)
    checks = (
        *plan.to_agent.checks(),
        *behavior_checks(
            tuple(scenario.conditions.get("behaviors") or ()),
            [t.text for t in recorded.turns if t.speaker is Speaker.CUSTOMER], agent_windows, caller_windows,
        ),
    )
    timed, times_source = _with_measured_times(recorded.turns, agent_windows, caller_windows)
    conversation = Conversation(
        call_id="", source=Source.SIMULATED, audio_path=str(recording), duration_seconds=round(call.ended_at, 2),
        turns=timed, tool_calls=recorded.tool_calls,
        agent_version=agent_version, scenario_id=scenario_id, expected_tool_calls=scenario.expected_tool_calls,
        forbidden_tool_calls=scenario.forbidden_tool_calls, tools_observed=True,
        extra={
            **recorded.extra, "end_reason": call.reason, "agent_interrupts": len(recorded.extra.get("interrupt", [])),
            "gaf_call_id": call.agent_call_id, "gaf_channel_id": channel_id, "times_source": times_source,
            "heard_windows": {"agent": len(agent_windows), "customer": len(caller_windows)},
            "conditions_check": [asdict(c) for c in checks],  # every condition switched on, measured on this call
        },
    )
    return SimulationOutput(
        conversation=conversation, audio_seconds=call.ended_at, audio_file=Path(recording), recorded_by_gaf=True,
    )
