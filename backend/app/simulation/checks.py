"""Checks of caller behaviors that the harness cannot force, so it confirms them from what was said.

``silence``, ``interrupts`` and ``fast`` are done by the harness itself (``pacing.py``, ``speed.py``) and are measured
on the call's timeline. ``changes`` is a request to the caller model, so it is confirmed from the transcript: a caller
turn after the first one corrects what was asked."""

from __future__ import annotations

from collections.abc import Sequence

from app.simulation.conditions import ConditionCheck

CORRECTIONS = ("actually", "changed my mind", "change my mind", "sorry, i meant", "no, i meant", "wait,", "wait ")


def changed_mind_check(customer_texts: Sequence[str]) -> ConditionCheck:
    """``ok`` when a caller turn after the first one corrects what was asked; ``measured`` counts those turns."""
    corrections = sum(1 for text in customer_texts[1:] if any(phrase in text.lower() for phrase in CORRECTIONS))
    return ConditionCheck("changes", 1, 1.0, float(corrections), "turns", corrections >= 1)


FAST_WPS = 3.2  # the caller's words per second at or above which they speak fast
SLOW_WPS = 2.2  # ... and at or below which they speak slowly
SILENCE_MEASURED_SECONDS = 5.0  # a caller "goes silent" when one reply came at least this long after the agent stopped
INTERRUPT_OVERLAP_SECONDS = 0.3  # the caller talked over the agent for at least this long


def _longest_wait(agent: Sequence[tuple[float, float]], caller: Sequence[tuple[float, float]]) -> float:
    waits = [
        start - max((end for _, end in agent if end <= start), default=0.0) for start, _ in caller
    ]
    return max(waits, default=0.0)


def _longest_overlap(agent: Sequence[tuple[float, float]], caller: Sequence[tuple[float, float]]) -> float:
    return max((min(a_end, c_end) - c_start for c_start, c_end in caller for a_start, a_end in agent
                if a_start <= c_start < a_end), default=0.0)


def behavior_checks(
    behaviors: Sequence[str], customer_texts: Sequence[str], agent: Sequence[tuple[float, float]],
    caller: Sequence[tuple[float, float]],
) -> tuple[ConditionCheck, ...]:
    """Each behavior the case switched on, measured on the call: when each side was heard (``agent`` and ``caller``
    are their stretches of audio) and what the caller said."""
    found: list[ConditionCheck] = []
    if "silence" in behaviors:
        wait = _longest_wait(agent, caller)
        found.append(ConditionCheck(
            "silence", 1, SILENCE_MEASURED_SECONDS, round(wait, 2), "seconds", wait >= SILENCE_MEASURED_SECONDS
        ))
    if "interrupts" in behaviors:
        overlap = _longest_overlap(agent, caller)
        found.append(ConditionCheck(
            "interrupts", 1, INTERRUPT_OVERLAP_SECONDS, round(overlap, 2), "seconds",
            overlap >= INTERRUPT_OVERLAP_SECONDS,
        ))
    spoken = sum(end - start for start, end in caller)
    pace = sum(len(text.split()) for text in customer_texts) / spoken if spoken else 0.0
    if "fast" in behaviors:
        found.append(ConditionCheck("fast", 1, FAST_WPS, round(pace, 2), "words/s", pace >= FAST_WPS))
    if "slow" in behaviors:
        found.append(ConditionCheck("slow", 1, SLOW_WPS, round(pace, 2), "words/s", 0 < pace <= SLOW_WPS))
    if "changes" in behaviors:
        found.append(changed_mind_check(customer_texts))
    return tuple(found)
