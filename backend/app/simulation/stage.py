"""Lets the code that places a call say what stage it has reached, without every simulator knowing about runs.
The run sets a reporter for the thread playing a call; a simulator calls ``report``; nothing happens if none is set."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar

_reporter: ContextVar[Callable[[str], None] | None] = ContextVar("call_stage_reporter", default=None)


def set_reporter(reporter: Callable[[str], None] | None) -> None:
    _reporter.set(reporter)


def report(stage: str) -> None:
    reporter = _reporter.get()
    if reporter is not None:
        reporter(stage)
