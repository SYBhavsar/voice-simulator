"""Calls as GAF stores them: the call row, the transcript, the event log and the recording, read by ``call_id``.

GAF writes all of it; nothing here writes. Calls live in channel-specific tables that share no base table, so a
call is looked up in each in turn.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.conversation import Conversation, Source, Speaker, ToolCall, Turn
from app.gaf.models import (
    GafCustomer,
    GafLlmLog,
    GafPlaygroundCall,
    GafPlivoCall,
    GafVoiceCallLog,
    GafVoiceChat,
    GafWhatsappCall,
)

TRANSCRIPT_TYPE = "audio_call_transcript"
# The event types that say something about how the call went; the rest of the log is provider and audio noise.
USEFUL_EVENTS = (
    "recording_started", "tool_call", "tool_result", "ttfa_latency", "interrupt", "dead_air", "call_summary",
    "voice_error",
)
_SPEAKERS = {"bot": Speaker.AGENT, "user": Speaker.CUSTOMER}


@dataclass(frozen=True)
class GafCall:
    call_id: str
    channel: str  # plivo | whatsapp | playground | chatsdk
    direction: str | None
    status: str | None
    duration_seconds: int | None
    started_at: datetime | None
    ended_at: datetime | None
    caller_id: str | None
    business_caller_id: str | None
    customer_id: int | str | None
    recording_path: str | None

    @property
    def has_recording(self) -> bool:
        return bool(self.recording_path)


@dataclass(frozen=True)
class TranscriptLine:
    speaker: Speaker
    text: str
    at: datetime  # naive, GAF's local time: the same clock as the events


@dataclass(frozen=True)
class GafEvent:
    event_type: str
    data: dict[str, Any]
    at: datetime
    correlation_id: str | None = None


def _plivo(row: GafPlivoCall) -> GafCall:
    return GafCall(
        call_id=row.call_id, channel="plivo", direction=row.direction, status=row.status,
        duration_seconds=row.talk_duration_seconds, started_at=row.initiation_time, ended_at=row.end_time,
        caller_id=row.customer_caller_id, business_caller_id=row.business_caller_id, customer_id=row.customer_id,
        recording_path=row.agf_recording_path or row.ext_recording_path,
    )


def _whatsapp(row: GafWhatsappCall) -> GafCall:
    return GafCall(
        call_id=row.call_id, channel="whatsapp", direction=row.direction, status=row.status,
        duration_seconds=row.duration_seconds, started_at=row.started_at, ended_at=row.ended_at,
        caller_id=row.customer_caller_id, business_caller_id=row.business_caller_id, customer_id=row.customer_id,
        recording_path=row.agf_recording_path or row.ext_recording_path,
    )


def _playground(row: GafPlaygroundCall) -> GafCall:
    # Playground rows keep the caller as free text, not a customers.id reference.
    return GafCall(
        call_id=row.call_id, channel=row.channel, direction=None, status=None,
        duration_seconds=row.duration_seconds, started_at=row.started_at, ended_at=row.ended_at,
        caller_id=row.customer_id, business_caller_id=None, customer_id=None, recording_path=row.recording_path,
    )


def get_call(session: Session, org_id: int, call_id: str) -> GafCall | None:
    plivo = session.scalars(
        select(GafPlivoCall).where(GafPlivoCall.org_id == org_id, GafPlivoCall.call_id == call_id)
    ).first()
    if plivo is not None:
        return _plivo(plivo)
    whatsapp = session.scalars(
        select(GafWhatsappCall).where(GafWhatsappCall.org_id == org_id, GafWhatsappCall.call_id == call_id)
    ).first()
    if whatsapp is not None:
        return _whatsapp(whatsapp)
    playground = session.scalars(
        select(GafPlaygroundCall).where(GafPlaygroundCall.org_id == org_id, GafPlaygroundCall.call_id == call_id)
    ).first()
    return _playground(playground) if playground is not None else None


def list_calls(session: Session, org_id: int) -> list[GafCall]:
    """Every call of the organization, newest first. Volumes are per-org call counts, so merging in memory is fine."""
    calls = [_plivo(r) for r in session.scalars(select(GafPlivoCall).where(GafPlivoCall.org_id == org_id))]
    calls += [_whatsapp(r) for r in session.scalars(select(GafWhatsappCall).where(GafWhatsappCall.org_id == org_id))]
    calls += [
        _playground(r) for r in session.scalars(select(GafPlaygroundCall).where(GafPlaygroundCall.org_id == org_id))
    ]
    calls.sort(key=lambda c: (c.started_at is not None, c.started_at), reverse=True)
    return calls


def _content(message: Any) -> str:
    """The text of a transcript row. GAF stores ``{"content": ...}`` as JSON, sometimes encoded twice."""
    for _ in range(2):
        if isinstance(message, str):
            try:
                message = json.loads(message)
            except ValueError:
                return str(message)
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if content is None:
        return ""
    return str(content) if isinstance(content, str) else json.dumps(content)


def transcript(session: Session, org_id: int, call_id: str) -> tuple[TranscriptLine, ...]:
    rows = session.scalars(
        select(GafVoiceChat)
        .where(GafVoiceChat.org_id == org_id, GafVoiceChat.call_id == call_id, GafVoiceChat.type == TRANSCRIPT_TYPE)
        .order_by(GafVoiceChat.message_id)
    )
    return tuple(
        TranscriptLine(speaker=_SPEAKERS[row.role], text=text, at=row.created_at)
        for row in rows
        if row.role in _SPEAKERS and (text := _content(row.message).strip())
    )


def events(session: Session, org_id: int, call_id: str) -> tuple[GafEvent, ...]:
    rows = session.scalars(
        select(GafVoiceCallLog)
        .where(
            GafVoiceCallLog.org_id == org_id, GafVoiceCallLog.call_id == call_id,
            GafVoiceCallLog.event_type.in_(USEFUL_EVENTS),
        )
        .order_by(GafVoiceCallLog.occurred_at, GafVoiceCallLog.id)
    )
    return tuple(GafEvent(r.event_type, r.data or {}, r.occurred_at, r.correlation_id) for r in rows)


def tool_names(session: Session, org_id: int, call_id: str | None = None) -> list[str]:
    """The tools the agent called, from the voice call logs: those of one call, or of every call in the org."""
    query = select(GafVoiceCallLog.data).where(
        GafVoiceCallLog.org_id == org_id, GafVoiceCallLog.event_type == "tool_call"
    )
    if call_id is not None:
        query = query.where(GafVoiceCallLog.call_id == call_id)
    return sorted({str(data["tool_name"]) for data in session.scalars(query) if data and data.get("tool_name")})


def call_cost(session: Session, org_id: int, call_id: str) -> float | None:
    """What GAF priced a voice call at, in dollars: the sum of its per-turn model calls. None when GAF has no rows
    for it yet or could not price one of them, because an unpriced turn is never free."""
    rows = list(
        session.scalars(
            select(GafLlmLog.cost_nanos).where(
                GafLlmLog.organization_id == org_id, GafLlmLog.source == "voice",
                (GafLlmLog.turn_key == f"voice:{call_id}") | GafLlmLog.turn_key.like(f"voice:{call_id}:%"),
            )
        )
    )
    if not rows or any(n is None for n in rows):
        return None
    return sum(n for n in rows if n is not None) / 1e9


def customer_names(session: Session, org_id: int, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = session.execute(
        select(GafCustomer.id, GafCustomer.name).where(GafCustomer.organization_id == org_id, GafCustomer.id.in_(ids))
    )
    return {row.id: row.name for row in rows if row.name}


def recording_location(call: GafCall) -> str | None:
    """Where the call's recording is on GAF's disk, as an absolute path, whether or not the file is there (the judge
    then says the file is missing). None when GAF has no recording or its path leaves GAF_STORAGE_DIR."""
    root = get_settings().gaf_storage_dir
    if not call.recording_path or not str(root):
        return None
    root = root.resolve()
    path = Path(call.recording_path)
    path = (path if path.is_absolute() else root / path).resolve()
    return str(path) if path.is_relative_to(root) else None


def resolve_recording(call: GafCall) -> Path | None:
    """The call's recording file on GAF's disk (read-only), or None when it is missing."""
    location = recording_location(call)
    return Path(location) if location and Path(location).is_file() else None


def _anchor(call_events: tuple[GafEvent, ...], lines: tuple[TranscriptLine, ...]) -> datetime | None:
    """Where second 0 of the recording is on the log's clock: the recording_started event, else the first log."""
    for event in call_events:
        if event.event_type == "recording_started":
            return event.at
    times = [e.at for e in call_events] + [line.at for line in lines]
    return min(times) if times else None


def _seconds(at: datetime, anchor: datetime | None) -> float | None:
    return round((at - anchor).total_seconds(), 2) if anchor is not None else None


def tool_calls(call_events: tuple[GafEvent, ...], anchor: datetime | None) -> tuple[ToolCall, ...]:
    """Tool calls from the log: ``tool_call`` carries the arguments and ``tool_result`` (same correlation id) what
    came back and how long it took."""
    results = {e.correlation_id: e for e in call_events if e.event_type == "tool_result" and e.correlation_id}
    calls: list[ToolCall] = []
    for event in call_events:
        if event.event_type != "tool_call":
            continue
        arguments = event.data.get("arguments")
        outcome = results.get(event.correlation_id) if event.correlation_id else None
        result = None
        if outcome is not None:
            result = {k: v for k, v in outcome.data.items() if k not in ("tool_name", "tool_call_id")}
        calls.append(ToolCall(
            name=str(event.data.get("tool_name", "")), arguments=arguments if isinstance(arguments, dict) else {},
            result=result, at=_seconds(event.at, anchor),
        ))
    return tuple(calls)


def to_conversation(session: Session, org_id: int, call_id: str) -> Conversation | None:
    """A GAF call in the shape every metric reads.

    Turn times are approximate: GAF stamps a transcript line to the second when it is saved, so they place a turn
    but do not time it. The metrics that need word timings still get them from the speech-to-text pass on the
    recording. ``tools_observed`` is true when GAF logged events for the call, since it logs every tool call it runs;
    a call with no log at all says nothing about tools.
    """
    call = get_call(session, org_id, call_id)
    if call is None:
        return None
    lines = transcript(session, org_id, call_id)
    call_events = events(session, org_id, call_id)
    anchor = _anchor(call_events, lines)
    turns = tuple(
        Turn(index=i, speaker=line.speaker, text=line.text, start=(t := _seconds(line.at, anchor) or 0.0), end=t)
        for i, line in enumerate(lines, start=1)
    )
    recording = resolve_recording(call)
    extra: dict[str, Any] = {"turn_times": "approximate", "channel": call.channel}
    for kind in ("ttfa_latency", "interrupt", "dead_air"):
        extra[kind] = [{"at": _seconds(e.at, anchor), **e.data} for e in call_events if e.event_type == kind]
    return Conversation(
        call_id=call_id, source=Source.PRODUCTION, audio_path=str(recording) if recording else None,
        duration_seconds=float(call.duration_seconds) if call.duration_seconds is not None else None,
        turns=turns, tool_calls=tool_calls(call_events, anchor), tools_observed=bool(call_events), extra=extra,
    )


# ── GAF's own call-log view: every event and every spoken line, each placed on the recording as GAF places it ──


@dataclass(frozen=True)
class LoggedEvent:
    id: int
    event_type: str
    data: dict[str, Any]
    correlation_id: str | None
    occurred_at: datetime  # naive, GAF's local time
    offset_ms: int | None  # into the recording, from its recording_started event; None when there is no such anchor


@dataclass(frozen=True)
class LoggedLine:
    id: int
    role: str  # user | bot
    content: str
    occurred_at: datetime  # when GAF saved the line, to the second
    offset_ms: int | None


def _offset_ms(at: datetime | None, anchor: datetime | None) -> int | None:
    """Milliseconds into the recording, as GAF's call log works it out. Negative stays negative: a real anomaly is
    kept visible rather than clamped, and nothing is guessed when there is no anchor."""
    return int((at - anchor).total_seconds() * 1000) if at is not None and anchor is not None else None


def logged_events(session: Session, org_id: int, call_id: str) -> tuple[LoggedEvent, ...]:
    """Every event GAF logged for the call, in order, with its position on the recording."""
    rows = list(session.scalars(
        select(GafVoiceCallLog)
        .where(GafVoiceCallLog.org_id == org_id, GafVoiceCallLog.call_id == call_id)
        .order_by(GafVoiceCallLog.occurred_at)
    ))
    anchor = next((r.occurred_at for r in rows if r.event_type == "recording_started"), None)
    return tuple(
        LoggedEvent(r.id, r.event_type, r.data or {}, r.correlation_id, r.occurred_at, _offset_ms(r.occurred_at, anchor))
        for r in rows
    )


def logged_lines(session: Session, org_id: int, call_id: str) -> tuple[LoggedLine, ...]:
    """The call's spoken lines in the order GAF saved them, each with its position on the recording."""
    anchor = next((e.occurred_at for e in logged_events(session, org_id, call_id) if e.event_type == "recording_started"), None)
    rows = session.scalars(
        select(GafVoiceChat)
        .where(GafVoiceChat.org_id == org_id, GafVoiceChat.call_id == call_id, GafVoiceChat.type == TRANSCRIPT_TYPE)
        .order_by(GafVoiceChat.created_at, GafVoiceChat.message_id)
    )
    return tuple(
        LoggedLine(r.message_id, r.role, _content(r.message), r.created_at, _offset_ms(r.created_at, anchor))
        for r in rows
    )
