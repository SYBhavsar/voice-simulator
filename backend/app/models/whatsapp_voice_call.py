from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Enum, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class WhatsappVoiceCall(Base):
    __tablename__ = "whatsapp_voice_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    org_id: Mapped[int] = mapped_column(BigId, nullable=False)
    customer_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    goal_template_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    customer_caller_id: Mapped[str] = mapped_column(String(255), nullable=False)
    business_caller_id: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    status: Mapped[str] = mapped_column(String(50), nullable=False, server_default="connecting")
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    direction: Mapped[str] = mapped_column(Enum("inbound", "outbound"), nullable=False, server_default="inbound")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ai_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    agf_recording_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ext_recording_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    call_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("call_id", name="whatsapp_voice_calls_call_id_unique"),
        Index("whatsapp_voice_calls_org_id_index", "org_id"),
        Index("whatsapp_voice_calls_status_index", "status"),
        Index("whatsapp_voice_calls_customer_id_index", "customer_id"),
    )
