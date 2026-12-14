"""What the Run tab sends and reads: start a run, see each call's progress, open one call."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RunRequest(BaseModel):
    """Which cases to call: the ids given, a whole suite, or every case when neither is named."""

    scenario_ids: list[int] | None = None
    suite: str | None = None


class RunAccepted(BaseModel):
    run_id: int
    call_count: int
    message: str


class CallRow(BaseModel):
    call_id: str
    scenario_key: str
    scenario_title: str
    stage: str  # queued | calling | recording | done | errored | skipped
    error: str | None = None
    error_class: str | None = None
    error_label: str | None = None
    elapsed_seconds: float | None = None


class ErrorGroup(BaseModel):
    error_class: str
    label: str
    count: int


class RunSummary(BaseModel):
    id: int
    status: str  # running | cancelling | completed | cancelled | interrupted
    started_at: datetime
    completed_at: datetime | None = None
    total_calls: int


class RunList(BaseModel):
    runs: list[RunSummary]


class RunDetail(RunSummary):
    calls: list[CallRow]
    error_groups: list[ErrorGroup]


class Turn(BaseModel):
    index: int
    speaker: str
    text: str
    start: float
    end: float


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    at: float | None = None


class ExpectedTool(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ConditionCheckOut(BaseModel):
    """One line condition or caller behavior, measured on the call: what its level promised and what was heard."""

    condition: str
    level: int
    target: float
    measured: float
    unit: str
    ok: bool


class CallDetail(BaseModel):
    call_id: str
    run_id: int
    scenario_id: int | None
    scenario_key: str
    scenario_title: str
    persona: str | None = None
    goal: str | None = None
    expected_behaviour: str | None = None
    stage: str
    error: str | None = None
    error_class: str | None = None
    error_label: str | None = None
    duration_seconds: float | None = None
    end_reason: str | None = None
    ended_by: str | None = None  # caller | agent | time limit | silence | replay | error
    # Which clock the turn times are on: "measured" (heard by the simulator) or "gaf" (GAF's stamps, to the second).
    times_source: str = "gaf"
    has_recording: bool
    turns: list[Turn]
    tool_calls: list[ToolCall]
    expected_tool_calls: list[ExpectedTool]
    forbidden_tool_calls: list[str]
    conditions_check: list[ConditionCheckOut] = []  # empty on a clean line


class Check(BaseModel):
    key: str
    name: str
    ok: bool
    reason: str


class Preflight(BaseModel):
    ok: bool
    checks: list[Check]


class TimelineEvent(BaseModel):
    id: int
    event_type: str
    data: dict[str, Any]
    correlation_id: str | None = None
    occurred_at: datetime | None = None
    offset_ms: int | None = None  # into the recording; null when GAF logged no recording_started to measure from


class TimelineMessage(BaseModel):
    id: int
    role: str  # user | bot
    content: str
    occurred_at: datetime | None = None
    offset_ms: int | None = None


class TimelineCall(BaseModel):
    """The call as GAF's own call-log page describes it."""

    call_id: str
    channel: str | None = None
    direction: str | None = None
    status: str | None = None
    duration_seconds: int | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    recording_url: str | None = None  # the mixed recording, ready for an audio element
    peaks_url: str | None = None  # how loud the customer and the agent each are over the call, for the waveform


class CallTimeline(BaseModel):
    call: TimelineCall
    events: list[TimelineEvent]
    transcript: list[TimelineMessage]


class SpeakerPeaksOut(BaseModel):
    seconds: float
    customer: list[float]
    agent: list[float]
