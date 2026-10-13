from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class PlivoVoiceCall(Base):
    __tablename__ = "plivo_voice_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    org_id: Mapped[int] = mapped_column(BigId, nullable=False)
    direction: Mapped[str] = mapped_column(String(20), nullable=False, server_default="inbound")
    call_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    customer_caller_id: Mapped[str] = mapped_column(String(255), nullable=False)
    business_caller_id: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, server_default="connecting")
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    initiation_time: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    answer_time: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    billed_duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    talk_duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    call_state: Mapped[str | None] = mapped_column(String(50), nullable=True)
    hangup_cause: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hangup_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    customer_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    goal_template_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    agf_recording_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ext_recording_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("call_id", name="plivo_voice_calls_call_id_unique"),
        Index("plivo_voice_calls_org_id_index", "org_id"),
    )
