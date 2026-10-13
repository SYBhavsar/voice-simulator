from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer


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
    source: str = "production"
    agent_version: str | None = None


class RunList(BaseModel):
    runs: list[RunSummary]


class Finding(BaseModel):
    message: str
    turn: int | None
    rule: str | None = None  # the rubric criterion behind the finding, when the rule has a rubric


class CriterionOut(BaseModel):
    id: str
    passed: bool
    turn: int | None
    evidence: str
    severity: str
    group: str


class MetricOut(BaseModel):
    metric: str
    group: str
    method: str
    status: str
    value: float | None
    unit: str
    detail: str | None


class MetricSummary(BaseModel):
    """One metric across a run: the mean of the calls that could be scored."""

    metric: str
    group: str
    method: str
    unit: str
    mean: float | None
    scored_calls: int
    not_applicable_calls: int


class RunResultRow(BaseModel):
    call_id: str
    status: str
    passed: bool | None
    finding_count: int
    error: str | None
    channel: str | None
    customer_label: str
    rule_id: int | None = None
    rule_version: int | None = None
    prompt_hash: str | None = None
    judge_provider: str | None = None
    judge_model: str | None = None
    findings: list[Finding] | None = None
    turn_count: int = 0
    metrics: list[MetricOut] = []
    criteria: list[CriterionOut] | None = None


class RunDetail(RunSummary):
    results: list[RunResultRow]
    metric_summary: list[MetricSummary] = []
    current_page: int
    per_page: int
    total: int
    last_page: int


class Verdict(BaseModel):
    # ``pass`` is a Python keyword, so the field is aliased.
    passed: bool | None = Field(default=None, serialization_alias="pass")
    errors: list[Finding | dict[str, Any]]
    criteria: list[CriterionOut] | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_criteria(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Rules without a rubric keep the verdict shape they always had."""
        data: dict[str, Any] = handler(self)
        if data.get("criteria") is None:
            data.pop("criteria", None)
        return data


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
