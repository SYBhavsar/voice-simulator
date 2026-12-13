"""GAF's tables as voice-evals reads them: only the columns it needs, on a base of their own so nothing here is
ever created or migrated in voice-evals' database."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, DateTime, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.database import BigId, UTCDateTime


class GafBase(DeclarativeBase):
    pass


class GafCustomer(GafBase):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    organization_id: Mapped[int] = mapped_column(BigId)
    name: Mapped[str | None] = mapped_column(String(255))


class GafPlaygroundCall(GafBase):
    __tablename__ = "playground_voice_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    call_id: Mapped[str] = mapped_column(String(255))
    org_id: Mapped[int] = mapped_column(BigId)
    session_id: Mapped[int | None] = mapped_column(BigId)
    channel: Mapped[str] = mapped_column(String(50))  # playground | chatsdk
    customer_id: Mapped[str | None] = mapped_column(String(255))
    recording_path: Mapped[str | None] = mapped_column(String(500))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)


class GafPlivoCall(GafBase):
    __tablename__ = "plivo_voice_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    call_id: Mapped[str] = mapped_column(String(255))
    org_id: Mapped[int] = mapped_column(BigId)
    direction: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(50))
    customer_caller_id: Mapped[str] = mapped_column(String(255))
    business_caller_id: Mapped[str] = mapped_column(String(255))
    initiation_time: Mapped[datetime | None] = mapped_column(UTCDateTime)
    end_time: Mapped[datetime | None] = mapped_column(UTCDateTime)
    talk_duration_seconds: Mapped[int | None] = mapped_column(Integer)
    customer_id: Mapped[int | None] = mapped_column(BigId)
    agf_recording_path: Mapped[str | None] = mapped_column(String(500))
    ext_recording_path: Mapped[str | None] = mapped_column(String(500))


class GafWhatsappCall(GafBase):
    __tablename__ = "whatsapp_voice_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    call_id: Mapped[str] = mapped_column(String(255))
    org_id: Mapped[int] = mapped_column(BigId)
    direction: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(50))
    customer_caller_id: Mapped[str] = mapped_column(String(255))
    business_caller_id: Mapped[str] = mapped_column(String(255))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    customer_id: Mapped[int | None] = mapped_column(BigId)
    agf_recording_path: Mapped[str | None] = mapped_column(String(500))
    ext_recording_path: Mapped[str | None] = mapped_column(String(500))


class GafVoiceChat(GafBase):
    """One transcript line (or tool row) of a call. ``message`` is JSON holding ``{"content": ...}``."""

    __tablename__ = "voice_chats"

    message_id: Mapped[int] = mapped_column(BigId, primary_key=True)
    org_id: Mapped[int] = mapped_column(BigId)
    call_id: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(255))  # user | bot | system | tool
    type: Mapped[str] = mapped_column(String(255))  # audio_call_transcript | tool_call | ...
    message: Mapped[Any] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime)  # naive, in GAF's local time


class GafVoiceCallLog(GafBase):
    __tablename__ = "voice_call_logs"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    call_id: Mapped[str] = mapped_column(String(255))
    org_id: Mapped[int] = mapped_column(BigId)
    event_type: Mapped[str] = mapped_column(String(50))
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    occurred_at: Mapped[datetime] = mapped_column(DateTime)  # naive, in GAF's local time, same clock as created_at
    correlation_id: Mapped[str | None] = mapped_column(String(255))


class GafLlmLog(GafBase):
    """One priced model call. A voice call writes one row per turn, source ``voice``, turn key ``voice:<call>:<n>``.
    ``cost_nanos`` is nano-dollars; null means GAF could not price it, which is never free."""

    __tablename__ = "llm_logs"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    organization_id: Mapped[int] = mapped_column(BigId)
    source: Mapped[str | None] = mapped_column(String(255))
    turn_key: Mapped[str | None] = mapped_column(String(255))
    cost_nanos: Mapped[int | None] = mapped_column(BigInteger)
