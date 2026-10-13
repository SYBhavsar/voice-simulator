from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RunRequest(BaseModel):
    call_ids: list[str] | None = None


class RunAccepted(BaseModel):
    accepted: bool
    call_count: int
    run_id: int | None = None
    message: str


class EvalSummary(BaseModel):
    evaluated: bool = False
    passed: bool | None = None
    error: str | None = None
    evaluated_at: str | None = None
    finding_count: int = 0


class CallRow(EvalSummary):
    """One call in the picker or results table, carrying its latest verdict."""

    call_id: str
    channel: str
    direction: str | None
    status: str | None
    duration_seconds: int | None
    started_at: datetime | None
    ended_at: datetime | None
    caller_id: str | None
    business_caller_id: str | None
    customer_id: int | str | None
    has_recording: bool
    customer_label: str
    eval_id: int | None


class EvalRow(CallRow):
    id: int | None


class ListSummary(BaseModel):
    total: int
    evaluated: int
    passed: int
    failed: int
    not_evaluated: int
    pass_rate: int


class CallPage(BaseModel):
    data: list[CallRow]
    current_page: int
    per_page: int
    total: int
    last_page: int
    summary: ListSummary
    judge_configured: bool = False


class EvalPage(CallPage):
    data: list[EvalRow]  # type: ignore[assignment]


class RunSummary(BaseModel):
    id: int
    trigger: str
    triggered_by: str | None
    status: str
    started_at: datetime
    completed_at: datetime | None
    total_calls: int
    passed_calls: int
    failed_calls: int
    done_calls: int | None


class RunList(BaseModel):
    runs: list[RunSummary]


class RunResultRow(BaseModel):
    call_id: str
    status: str
    passed: bool | None
    finding_count: int
    error: str | None
    channel: str | None
    customer_label: str


class RunDetail(RunSummary):
    results: list[RunResultRow]
    current_page: int
    per_page: int
    total: int
    last_page: int


class Finding(BaseModel):
    message: str
    turn: int | None


class Verdict(BaseModel):
    # ``pass`` is a Python keyword, so the field is aliased.
    passed: bool | None = Field(default=None, serialization_alias="pass")
    errors: list[Finding | dict[str, Any]]


class CallDetail(EvalSummary):
    call_id: str
    channel: str
    direction: str | None
    status: str | None
    duration_seconds: int | None
    started_at: datetime | None
    ended_at: datetime | None
    caller_id: str | None
    business_caller_id: str | None
    customer_id: int | str | None
    has_recording: bool


class VoiceEvalDetail(BaseModel):
    call: CallDetail
    transcript: list[dict[str, Any]]
    transcript_model: str | None
    transcript_provider: str | None
    judge_model: str | None
    judge_log_id: int | None
    judge_verdict: Verdict
