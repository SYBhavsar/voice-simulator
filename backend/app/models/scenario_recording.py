from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class ScenarioRecording(Base):
    """A pre-recorded call that stands in for a live one: audio of an agent handling a scenario, plus
    what the agent's logs say it did. Running a recorded simulation scores these as if the call had
    just happened, so only the source of the call differs from a real evaluation."""

    __tablename__ = "scenario_recordings"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    scenario_key: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_version: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    recording_path: Mapped[str] = mapped_column(String(500), nullable=False)
    # True for generated tones standing in for speech: they must not be graded by a real judge.
    placeholder_audio: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Optional hand or tool transcript with timings; when absent the ASR transcribes the audio.
    turns: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    source_file: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (UniqueConstraint("organization_id", "source_file", name="scenario_recordings_source_unique"),)
