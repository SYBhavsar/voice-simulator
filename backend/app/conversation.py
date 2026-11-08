"""The one shape every metric reads, whether the call was simulated before deployment or recorded
in production, so a score means the same thing on both sides."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Source(StrEnum):
    SIMULATED = "simulated"
    PRODUCTION = "production"


class Speaker(StrEnum):
    CUSTOMER = "customer"
    AGENT = "agent"


@dataclass(frozen=True)
class Word:
    text: str
    start: float  # seconds from the start of the recording
    end: float


@dataclass(frozen=True)
class Turn:
    """One speaker's continuous stretch of speech. Turns may overlap in time."""

    index: int  # 1-based, matching the turn numbers findings point at
    speaker: Speaker
    text: str
    start: float
    end: float
    words: tuple[Word, ...] = ()


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    result: dict[str, Any] | None = None
    at: float | None = None
    mocked: bool = False  # answered by a canned response; the real tool was not run


@dataclass(frozen=True)
class ExpectedToolCall:
    """A tool call a scenario requires. ``arguments`` are the ones that must match; the agent may
    pass others."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Conversation:
    call_id: str
    source: Source
    audio_path: str | None = None
    duration_seconds: float | None = None
    # Empty until an ASR has run; metrics that need them declare so and are skipped meanwhile.
    turns: tuple[Turn, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    agent_version: str | None = None
    # Simulated runs only: the scenario they were generated from, and its expected outcome.
    scenario_id: str | None = None
    expected_tool_calls: tuple[ExpectedToolCall, ...] = ()
    forbidden_tool_calls: tuple[str, ...] = ()
    # True when every tool call was observed, so an empty ``tool_calls`` means "none made" and not
    # "unknown". Simulations see everything; a production recording usually does not.
    tools_observed: bool = False
    extra: dict[str, Any] = field(default_factory=dict)
