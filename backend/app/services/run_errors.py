"""Why a call did not produce a verdict, in a few classes a person can act on. The raw text is always kept beside
the class, so nothing is lost by grouping."""

from __future__ import annotations

from app.simulation.tools import ToolBlockedError

LABELS: dict[str, str] = {
    "gaf_unreachable": "GAF unreachable",
    "not_configured": "Not configured",
    "caller_failed": "Caller (Gemini) failed",
    "timeout": "Timed out",
    "tool_blocked": "Tool blocked",
    "judge_failure": "Judge failure",
    "other": "Other error",
}
CAP_REACHED, CANCELLED = "cap_reached", "cancelled"
SKIP_TEXT = {CAP_REACHED: "Spend cap reached", CANCELLED: "Cancelled"}


class CallTimeout(TimeoutError):
    """A call ran past its time limit and was given up on."""


_MESSAGE_CLASSES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("timeout", ("timed out", "timeouterror")),
    ("not_configured", ("is not set",)),
    ("caller_failed", ("gemini",)),
    ("gaf_unreachable", (
        "cannot reach the voice agent", "did not start the call", "connect call failed", "connection refused",
        "connectionrefused", "connection closed", "gaf did not", "gaf has no record", "gaf's recording",
        "temporary failure in name resolution",
    )),
    ("tool_blocked", ("which this scenario does not mock",)),
    ("judge_failure", ("judge failed", "recording produced no speech")),
)


def classify_message(message: str) -> str:
    text = message.lower()
    return next((cls for cls, needles in _MESSAGE_CLASSES if any(n in text for n in needles)), "other")


def classify_exception(exc: BaseException, scoring: bool) -> str:
    """The class of what a call raised; ``scoring`` says it was the judge's step that raised it."""
    if isinstance(exc, ToolBlockedError):
        return "tool_blocked"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if scoring:
        return "judge_failure"
    if isinstance(exc, ConnectionError | OSError):
        return "gaf_unreachable"
    return classify_message(f"{type(exc).__name__} {exc}")
