from datetime import datetime

from sqlalchemy import Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class VoiceEvalMetricScore(Base):
    """One metric's score for one call, frozen against the run that produced it."""

    __tablename__ = "voice_eval_metric_scores"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    run_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("voice_eval_runs.id", ondelete="CASCADE"), nullable=False
    )
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    group: Mapped[str] = mapped_column(String(16), nullable=False)  # accuracy | experience
    method: Mapped[str] = mapped_column(String(16), nullable=False)  # deterministic | judge | inferred
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # scored | not_applicable
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ratio")
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (UniqueConstraint("run_id", "call_id", "metric", name="voice_eval_metric_scores_unique"),)
