from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class GoldenLabel(Base):
    """A human's verdict on one criterion of one call: the ground truth the judge is measured against."""

    __tablename__ = "golden_labels"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    criterion_id: Mapped[str] = mapped_column(String(64), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)  # the human says the agent met it
    labeled_by: Mapped[str] = mapped_column(String(255), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (UniqueConstraint("organization_id", "call_id", "criterion_id", name="golden_labels_unique"),)


class JudgeCalibration(Base):
    """One measurement of a judge (a rule version on a provider and model) against the golden set."""

    __tablename__ = "judge_calibrations"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    rule_id: Mapped[int] = mapped_column(BigId, nullable=False)
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    repeats: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="running")
    total_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    errored_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class JudgeCalibrationResult(Base):
    """What the judge said about one criterion of one call across the repeats, beside the human label."""

    __tablename__ = "judge_calibration_results"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    calibration_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("judge_calibrations.id", ondelete="CASCADE"), nullable=False
    )
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    criterion_id: Mapped[str] = mapped_column(String(64), nullable=False)
    human_passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    judge_pass_votes: Mapped[int] = mapped_column(Integer, nullable=False)
    repeats: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("calibration_id", "call_id", "criterion_id", name="judge_calibration_results_unique"),
    )
