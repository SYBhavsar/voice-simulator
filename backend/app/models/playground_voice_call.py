from datetime import datetime

from sqlalchemy import Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class PlaygroundVoiceCall(Base):
    __tablename__ = "playground_voice_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    org_id: Mapped[int] = mapped_column(BigId, nullable=False)
    session_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    channel: Mapped[str] = mapped_column(String(50), nullable=False)  # playground | chatsdk
    customer_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ai_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    recording_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("call_id", name="playground_voice_calls_call_id_unique"),
        Index("playground_voice_calls_org_id_index", "org_id"),
        Index("playground_voice_calls_channel_index", "channel"),
    )
