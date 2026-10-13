from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class VoiceEval(Base):
    """The latest verdict for one voice call, keyed by call_id (the only id the three call tables share)."""

    __tablename__ = "voice_evals"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    channel: Mapped[str] = mapped_column(String(50), nullable=False)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    transcript: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    transcript_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    transcript_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    transcript_ran_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    turn_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    judge_verdict: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    judge_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    judge_ran_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    judge_log_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    # Why the call could not be evaluated; set instead of a verdict so it is never read as a failure.
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("organization_id", "call_id", name="voice_evals_org_call_unique"),
        Index("voice_evals_org_created_at_index", "organization_id", "created_at"),
    )
