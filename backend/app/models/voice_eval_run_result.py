from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class VoiceEvalRunResult(Base):
    """One call's outcome, frozen against the run that produced it."""

    __tablename__ = "voice_eval_run_results"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    run_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("voice_eval_runs.id", ondelete="CASCADE"), nullable=False
    )
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    # passed | failed | errored | skipped
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What judged this call, so runs on different rule versions can be told apart. Null when no
    # rule was active (skipped) or the row predates versioning.
    rule_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    rule_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    judge_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    judge_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Frozen copy of the findings, since voice_evals only keeps the latest verdict per call.
    findings: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # Frozen per-criterion verdicts when the rule had a rubric; null otherwise.
    criteria: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    turn_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (UniqueConstraint("run_id", "call_id", name="voice_eval_run_results_unique"),)
