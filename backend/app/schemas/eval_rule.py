from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.judge.base import JUDGE_PROVIDERS
from app.rubric import parse_rubric


class EvalRulePayload(BaseModel):
    """Create/replace payload for a voice judge rule."""

    model_config = {"extra": "forbid"}

    name: str = Field(..., min_length=1, max_length=255)
    rule_type: Literal["voice_judge"]
    definition: dict[str, Any]
    status: Literal["active", "inactive"] = "active"

    @model_validator(mode="after")
    def _validate_definition(self) -> EvalRulePayload:
        parse_rubric(self.definition)  # raises ValueError, reported as a 422, for a malformed rubric
        agent = self.definition.get("agent")
        if agent is None:
            return self
        if not isinstance(agent, dict):
            raise ValueError("'agent' must be an object")
        provider = agent.get("provider")
        if provider is not None and provider not in JUDGE_PROVIDERS:
            raise ValueError(
                f"'agent.provider' must be one of {sorted(JUDGE_PROVIDERS)} for a voice judge; "
                "the judge listens to the recording"
            )
        return self


class Creator(BaseModel):
    name: str


class EvalRuleOut(BaseModel):
    id: int
    name: str
    rule_type: str
    definition: dict[str, Any]
    status: str
    version: int
    creator: Creator | None
    created_at: str | None
    updated_at: str | None


class EvalRuleVersionOut(BaseModel):
    version: int
    name: str
    definition: dict[str, Any]
    definition_hash: str
    created_at: str | None


class EvalRuleVersionList(BaseModel):
    versions: list[EvalRuleVersionOut]


class EvalRuleList(BaseModel):
    rules: list[EvalRuleOut]


class SeedResult(BaseModel):
    created: int
    skipped: int


class Deleted(BaseModel):
    message: str


def to_iso(value: datetime | None) -> str | None:
    return str(value) if value else None
