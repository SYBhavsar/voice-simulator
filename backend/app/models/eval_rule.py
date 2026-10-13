from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Enum, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class EvalRule(Base):
    """A configured judge rule. The demo only uses ``voice_judge``; the other types stay in the
    enum so rows exported from the source load unchanged."""

    __tablename__ = "eval_rules"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    rule_type: Mapped[str] = mapped_column(
        Enum("rule", "llm_judge", "tool", "voice_judge", name="eval_rules_rule_type_enum"), nullable=False
    )
    definition: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("active", "inactive", name="eval_rules_status_enum"), nullable=False, server_default="active"
    )
    # Bumped whenever the name or definition changes; eval_rule_versions keeps each one.
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by: Mapped[int | None] = mapped_column(BigId, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (Index("eval_rules_organization_id_status_index", "organization_id", "status"),)
