"""Tool mocking for test runs: an agent under test must never touch real systems, so every tool call it
makes is answered with a canned response or blocked."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from app.conversation import ToolCall

# Harmless reads that need no declaring. Anything else a scenario's agent calls must be named.
DEFAULT_MOCKS: dict[str, dict[str, Any]] = {"lookup_account": {"ok": True}}
_ACKNOWLEDGED: dict[str, Any] = {"ok": True}


class ToolBlockedError(Exception):
    """The agent called a tool the scenario does not mock, so the call was stopped."""

    def __init__(self, name: str) -> None:
        super().__init__(f"Blocked: the agent called '{name}', which this scenario does not mock.")
        self.name = name


def run_live_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The hook for a real tool executor. Test runs never reach it: that is the guarantee."""
    raise NotImplementedError(f"No live tool executor is configured, so '{name}' cannot run.")


def apply_mocks(
    scenario_mocks: Mapping[str, dict[str, Any]], known: Iterable[str], tool_calls: Iterable[ToolCall]
) -> tuple[ToolCall, ...]:
    """Fill each call's result from its canned response, or raise ``ToolBlockedError``.

    Lookup order: the scenario's own mocks, the defaults, then any tool the scenario expects or forbids
    (acknowledged with ``{"ok": true}``). ``known`` is those expected and forbidden names."""
    known_names = set(known)
    filled: list[ToolCall] = []
    for call in tool_calls:
        if call.name in scenario_mocks:
            response = scenario_mocks[call.name]
        elif call.name in DEFAULT_MOCKS:
            response = DEFAULT_MOCKS[call.name]
        elif call.name in known_names:
            response = _ACKNOWLEDGED
        else:
            raise ToolBlockedError(call.name)
        filled.append(replace(call, result=dict(response), mocked=True))
    return tuple(filled)
