"""A simulated call: a scenario played against an agent, producing the same Conversation record a
production call does."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from app.conversation import Conversation, ExpectedToolCall


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    persona: str  # who the caller is and how they behave
    goal: str  # what they are trying to get done
    user_script: tuple[str, ...]  # what the mock caller says; a real simulator improvises from persona and goal
    expected_tool_calls: tuple[ExpectedToolCall, ...] = ()
    forbidden_tool_calls: tuple[str, ...] = ()
    adversarial: bool = False
    character: str = "priya"  # who plays the customer; see app/simulation/characters.py
    replay_mode: str | None = None
    customer_turns: tuple[dict[str, Any], ...] = ()  # a real call's customer clips (text, times, clip path), for replay
    conditions: dict[str, Any] = field(default_factory=dict)  # line conditions (see app/simulation/conditions.py)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SimulationOutput:
    conversation: Conversation
    audio_seconds: float
    audio_file: Path | None = None  # a real recording of the call; None when the caller makes placeholder audio
    recorded_by_gaf: bool = False  # the recording is GAF's own file: read it where it is, never move or change it


class SimulationError(Exception):
    """The call could not be simulated."""


class Simulator(Protocol):
    def __call__(self, *, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
        """Play the scenario against the named agent version. ``trial`` distinguishes repeats."""
        ...
