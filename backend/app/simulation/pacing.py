"""When the caller speaks: how long they wait before replying and whether they talk over the agent.

The harness decides this, not the caller model, so it can be measured on the call. ``silence`` holds the first reply
for ``SILENCE_SECONDS``; ``interrupts`` cuts in once, after the agent has spoken ``INTERRUPT_AFTER`` seconds of a
turn that is not the greeting."""

from __future__ import annotations

SILENCE_SECONDS = 6.0
INTERRUPT_AFTER = 1.5


class CallerPacing:
    def __init__(self, gap: float, behaviors: tuple[str, ...] | list[str]) -> None:
        self._gap = gap
        self._silent = "silence" in behaviors
        self._interrupts = "interrupts" in behaviors
        self._replies = 0
        self._interrupted = False

    def reply_gap(self) -> float:
        """The wait before the next caller reply; ask once per reply."""
        first = self._replies == 0
        self._replies += 1
        return SILENCE_SECONDS if first and self._silent else self._gap

    def interrupt_now(self, turn_index: int, speaking_for: float) -> bool:
        """True once, when the caller should talk over the agent's turn ``turn_index`` (0 is the greeting)."""
        if not self._interrupts or self._interrupted or turn_index < 1 or speaking_for < INTERRUPT_AFTER:
            return False
        self._interrupted = True
        return True
