from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Float, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class VoiceEvalRun(Base):
    __tablename__ = "voice_eval_runs"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    triggered_by: Mapped[int | None] = mapped_column(BigId, nullable=True)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False, server_default="selected")
    # production: judged real calls. simulated: scenarios played against an agent version.
    source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="production")
    agent_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # A copy of the build's snapshot (prompt, model, settings) taken when the run started; null if it had none.
    build_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="running")
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    total_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    passed_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    failed_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Simulation limits: calls played at once, and the most a run may spend (null = no cap).
    max_concurrent: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    spend_cap: Mapped[float | None] = mapped_column(Float, nullable=True)
    # What the run was asked to do, to refuse the same run started twice in quick succession.
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    spent: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (Index("voice_eval_runs_org_started_index", "organization_id", "started_at"),)
