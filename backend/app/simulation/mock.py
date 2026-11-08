"""Deterministic offline simulator: a scripted caller against a stand-in agent whose reliability
depends on its version string, so two versions score differently and the demo can compare them.

Nothing here is speech. It exists so the whole pre-deployment pipeline runs without keys; a real
simulator (a caller placing live calls) plugs in behind the same interface."""

from __future__ import annotations

import hashlib
from typing import Any

from app.conversation import Conversation, Source, Speaker, ToolCall, Turn, Word
from app.simulation.base import Scenario, SimulationOutput
from app.simulation.characters import character_by_id

_WORD_SECONDS = 0.35
_ACKS = ("Sure, I can help with that.", "Understood.", "Of course, one moment.", "Got it, thank you.")


def _digest(*parts: str) -> bytes:
    return hashlib.sha256(":".join(parts).encode()).digest()


def agent_unreliability(agent_version: str) -> float:
    """Chance the stand-in agent mishandles a scenario, 0.10 to 0.50 by version."""
    return 0.10 + 0.05 * (_digest(agent_version)[0] % 9)


def _mutate(arguments: dict[str, Any]) -> dict[str, Any]:
    """The same call with one argument wrong: the mishearing the accuracy metrics exist to catch."""
    changed = dict(arguments)
    for key, value in changed.items():
        changed[key] = value + 1 if isinstance(value, int) and not isinstance(value, bool) else f"{value}-wrong"
        break
    return changed


def _plan_tool_calls(scenario: Scenario, digest: bytes, unreliability: float) -> list[tuple[str, dict[str, Any]]]:
    plan = [(e.name, dict(e.arguments)) for e in scenario.expected_tool_calls]
    if digest[0] / 255 < unreliability:
        mode = digest[1] % 3
        if mode == 2 and scenario.forbidden_tool_calls:
            plan.append((scenario.forbidden_tool_calls[0], {}))  # does what it must not
        elif mode == 1 and len(plan) > 1:
            plan.pop()  # forgets a step
        elif plan:
            plan[0] = (plan[0][0], _mutate(plan[0][1]))  # right tool, wrong details
    if digest[2] % 4 == 0:
        plan.append(("lookup_account", {}))  # harmless but unwanted
    return plan


def mock_simulator(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
    digest = _digest(agent_version, scenario.key, str(trial))
    plan = _plan_tool_calls(scenario, digest, agent_unreliability(agent_version))
    latency = 0.5 + (_digest(agent_version)[1] % 10) / 8  # a version's typical reply delay, 0.5 to 1.6 s
    voice = character_by_id(scenario.character)
    return render_call(scenario, scenario_id, agent_version, plan, digest, latency, voice.gap, voice.pace)


def render_call(
    scenario: Scenario, scenario_id: str, agent_version: str, plan: list[tuple[str, dict[str, Any]]],
    digest: bytes, latency: float, customer_gap: float = 0.4, pace: float = 1.0,
) -> SimulationOutput:
    """The scenario's conversation with the given tool calls made, laid out on a timeline."""
    lines: list[tuple[Speaker, str]] = [(Speaker.AGENT, "Hello, thanks for calling. How can I help you today?")]
    for position, said in enumerate(scenario.user_script):
        lines.append((Speaker.CUSTOMER, said))
        lines.append((Speaker.AGENT, _ACKS[(digest[3] + position) % len(_ACKS)]))
    lines.append((Speaker.AGENT, "Is there anything else I can help with? Goodbye."))

    turns: list[Turn] = []
    agent_turn_starts: list[float] = []
    cursor = 0.0
    for position, (speaker, text) in enumerate(lines):
        gap = latency + (digest[(position + 4) % len(digest)] % 10) / 20 if speaker is Speaker.AGENT else customer_gap
        start = cursor + gap if position else 0.0
        words: list[Word] = []
        at = start
        for token in text.split():
            words.append(Word(text=token, start=round(at, 2), end=round(at + _WORD_SECONDS * pace, 2)))
            at += _WORD_SECONDS * pace
        turns.append(Turn(index=position + 1, speaker=speaker, text=text, start=round(start, 2),
                          end=round(at, 2), words=tuple(words)))
        if speaker is Speaker.AGENT:
            agent_turn_starts.append(start)
        cursor = at

    # Tool calls land on the agent replies after the caller has spoken, spread in order.
    replies = agent_turn_starts[1:] or agent_turn_starts
    tool_calls = tuple(
        ToolCall(name=name, arguments=args, result={"ok": True}, at=round(replies[min(i, len(replies) - 1)] + 0.3, 2))
        for i, (name, args) in enumerate(plan)
    )
    conversation = Conversation(
        call_id="", source=Source.SIMULATED, duration_seconds=round(cursor, 2), turns=tuple(turns),
        tool_calls=tool_calls, agent_version=agent_version, scenario_id=scenario_id,
        expected_tool_calls=scenario.expected_tool_calls, forbidden_tool_calls=scenario.forbidden_tool_calls,
        tools_observed=True,
    )
    return SimulationOutput(conversation=conversation, audio_seconds=cursor)
