"""Strict replay: the customer of a recorded call keeps the timing they had in the original call, while the
agent answers relative to when the customer actually finished. Where the two then clash, the call reports it.

Only the customer's timing is replayed. The recording is one mixed track, so the customer's own audio is not
available, and the generated audio is still tones."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from app.conversation import Conversation, Speaker, ToolCall, Turn, Word


@dataclass(frozen=True)
class Divergence:
    turn: int  # the customer turn (its number in the call) at which the replay and the agent clash
    kind: str  # talk_over: the agent was still speaking. late_reply: the agent had not answered yet.
    at: float
    message: str


def _words(turn: Turn, start: float, end: float) -> tuple[Word, ...]:
    tokens = turn.text.split()
    if not tokens:
        return ()
    step = (end - start) / len(tokens)
    return tuple(
        Word(text=token, start=round(start + i * step, 2), end=round(start + (i + 1) * step, 2))
        for i, token in enumerate(tokens)
    )


def apply_strict(
    conversation: Conversation, fixed: list[dict[str, Any]]
) -> tuple[Conversation, list[Divergence]]:
    """The conversation with the customer's turns put back on their original timing, and where it diverges."""
    turns: list[Turn] = []
    shift: dict[int, float] = {}  # turn index -> how far it moved
    customer_end: float | None = None  # when the latest customer turn ended, before and after the move
    original_end: float | None = None
    seen = 0
    for turn in conversation.turns:
        if turn.speaker is Speaker.CUSTOMER and seen < len(fixed):
            start, end = float(fixed[seen]["start"]), float(fixed[seen]["end"])
            seen += 1
            moved = replace(turn, start=start, end=end, words=_words(turn, start, end))
            original_end, customer_end = turn.end, end
        elif turn.speaker is Speaker.AGENT and customer_end is not None and original_end is not None:
            start = round(customer_end + (turn.start - original_end), 2)
            delta = start - turn.start
            moved = replace(
                turn, start=start, end=round(turn.end + delta, 2),
                words=tuple(
                    replace(w, start=round(w.start + delta, 2), end=round(w.end + delta, 2)) for w in turn.words
                ),
            )
        else:
            moved = turn
        shift[turn.index] = moved.start - turn.start
        turns.append(moved)

    tool_calls = tuple(_moved_call(call, conversation.turns, shift) for call in conversation.tool_calls)
    duration = round(max((t.end for t in turns), default=conversation.duration_seconds or 0.0), 2)
    changed = replace(conversation, turns=tuple(turns), tool_calls=tool_calls, duration_seconds=duration)
    return changed, divergences(changed.turns)


def _moved_call(call: ToolCall, original: tuple[Turn, ...], shift: dict[int, float]) -> ToolCall:
    if call.at is None:
        return call
    carrier = [t for t in original if t.speaker is Speaker.AGENT and t.start <= call.at]
    if not carrier:
        return call
    return replace(call, at=round(call.at + shift[carrier[-1].index], 2))


def divergences(turns: tuple[Turn, ...]) -> list[Divergence]:
    """Customer turns that start while the agent is speaking, or before the agent answered the one before."""
    found: list[Divergence] = []
    customers = [t for t in turns if t.speaker is Speaker.CUSTOMER]
    for number, customer in enumerate(customers):
        talking = [a for a in turns if a.speaker is Speaker.AGENT and a.start < customer.start < a.end]
        if talking:
            found.append(Divergence(
                customer.index, "talk_over", customer.start,
                f"The agent was still speaking (turn {talking[0].index}) when the customer started.",
            ))
            continue
        if number == 0:
            continue
        previous = customers[number - 1]
        reply = next((t for t in turns if t.speaker is Speaker.AGENT and t.index > previous.index), None)
        if reply is not None and reply.start >= customer.start:
            found.append(Divergence(
                customer.index, "late_reply", customer.start,
                "The customer spoke again before the agent had answered their previous turn.",
            ))
    return found
