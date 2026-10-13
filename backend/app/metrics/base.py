"""What a metric is, what it needs, and how a score says where it came from."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from app.conversation import Conversation


class Group(StrEnum):
    ACCURACY = "accuracy"
    EXPERIENCE = "experience"


class Method(StrEnum):
    """How the number was produced; carried on every score so pre- and post-deployment results
    are never silently mixed."""

    DETERMINISTIC = "deterministic"
    JUDGE = "judge"
    INFERRED = "inferred"


class Need(StrEnum):
    AUDIO = "audio"
    TRANSCRIPT = "transcript"
    WORD_TIMESTAMPS = "word_timestamps"
    TOOL_CALLS = "tool_calls"
    EXPECTED_OUTCOME = "expected_outcome"  # only simulated scenarios know this


class Status(StrEnum):
    SCORED = "scored"
    NOT_APPLICABLE = "not_applicable"  # the conversation lacks an input this metric needs


@dataclass(frozen=True)
class MetricScore:
    metric: str
    group: Group
    method: Method
    status: Status
    value: float | None = None
    unit: str = "ratio"  # ratio (0..1) | seconds | count
    detail: str | None = None


@dataclass(frozen=True)
class MetricSpec:
    name: str
    group: Group
    method: Method
    needs: frozenset[Need]
    unit: str = "ratio"


MetricFn = Callable[[Conversation], MetricScore]


def available(conversation: Conversation) -> frozenset[Need]:
    """The inputs this conversation actually has."""
    have: set[Need] = set()
    if conversation.audio_path:
        have.add(Need.AUDIO)
    if conversation.turns:
        have.add(Need.TRANSCRIPT)
        if all(t.words for t in conversation.turns):
            have.add(Need.WORD_TIMESTAMPS)
    if conversation.tool_calls or conversation.tools_observed:
        have.add(Need.TOOL_CALLS)
    if conversation.expected_tool_calls or conversation.forbidden_tool_calls:
        have.add(Need.EXPECTED_OUTCOME)
    return frozenset(have)
