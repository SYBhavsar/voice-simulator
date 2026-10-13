from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class LabelPayload(BaseModel):
    model_config = {"extra": "forbid"}

    # criterion id -> true when the agent met it
    labels: dict[str, bool] = Field(..., min_length=1)
    note: str | None = Field(default=None, max_length=2000)


class GoldenCall(BaseModel):
    call_id: str
    labels: dict[str, bool]
    labeled_by: str
    note: str | None
    updated_at: datetime | None


class GoldenList(BaseModel):
    calls: list[GoldenCall]
    label_count: int


class CalibrationRequest(BaseModel):
    repeats: int = Field(default=3, ge=1, le=5)


class CalibrationAccepted(BaseModel):
    calibration_id: int
    call_count: int
    message: str


class CalibrationSummary(BaseModel):
    id: int
    rule_id: int
    rule_version: int
    provider: str
    model: str | None
    repeats: int
    status: str
    total_calls: int
    errored_calls: int
    started_at: datetime
    completed_at: datetime | None


class CalibrationList(BaseModel):
    calibrations: list[CalibrationSummary]


class CriterionReport(BaseModel):
    criterion_id: str
    severity: str | None
    group: str | None
    labels: int
    ties: int
    true_failures: int
    false_failures: int
    missed_failures: int
    true_passes: int
    agreement: float | None
    precision: float | None
    recall: float | None
    kappa: float | None
    stability: float | None
    flip_rate: float | None
    reliable: bool


class OverallReport(BaseModel):
    """Call-level pass/fail, rolled up from the human labels and from the judge's majority votes."""

    calls: int  # fully labelled calls with a decided judge verdict
    agreement: float | None
    false_passes: int  # the judge passed a call the human failed
    false_fails: int  # the judge failed a call the human passed


class CalibrationDetail(CalibrationSummary):
    criteria: list[CriterionReport]
    overall: OverallReport | None
    min_labels: int
    min_kappa: float
