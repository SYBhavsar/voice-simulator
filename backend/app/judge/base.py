"""Shared judge contract: what a provider receives and what it must return."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

# Appended to every voice judge prompt, default or custom, so the output contract holds whatever
# the rule's author wrote. Their prompt says what to judge; this says what to listen to and return.
VOICE_JUDGE_CONTRACT = (
    "\n\nYou are given the call's audio. Judge what you hear, including how it "
    "was said: pace, interruptions, hesitation, dead air, and whether the agent's tone suited the "
    "moment.\n\n"
    'Also return the transcript you heard as "transcript": consecutive turns, verbatim, in the '
    "language and script actually spoken, each labelled 'customer' or 'agent'. Do not translate "
    "or transliterate it. For every error you report, set \"turn\" to the 1-based index of the "
    "transcript turn where the problem occurs, or null when no single turn is responsible."
)

VOICE_JUDGE_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "transcript": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "speaker": {"type": "STRING", "enum": ["customer", "agent"]},
                    "text": {"type": "STRING"},
                },
                "required": ["speaker", "text"],
            },
        },
        "pass": {"type": "BOOLEAN"},
        "errors": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "message": {"type": "STRING"},
                    "turn": {"type": "INTEGER", "nullable": True},
                },
                "required": ["message"],
            },
        },
    },
    "required": ["transcript", "pass", "errors"],
}

# Providers that can hear a recording, and the model each uses when a rule names none.
DEFAULT_MODELS: dict[str, str] = {"mock": "mock-judge-1", "google": "gemini-3.6-flash", "openai": "gpt-audio"}
JUDGE_PROVIDERS = frozenset(DEFAULT_MODELS)

_CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


class VoiceJudgeError(Exception):
    """The call could not be judged."""


@dataclass(frozen=True)
class AgentConfig:
    provider: str
    model: str | None
    prompt: str


@dataclass(frozen=True)
class SpokenTurn:
    speaker: str
    text: str


@dataclass(frozen=True)
class JudgeFinding:
    message: str
    turn: int | None


@dataclass(frozen=True)
class JudgeResult:
    transcript: list[SpokenTurn]
    passed: bool
    errors: list[JudgeFinding] = field(default_factory=list)
    model: str = ""


class JudgeProvider(Protocol):
    def __call__(self, *, file_path: str, call_id: str, prompt: str, model: str) -> str:
        """Return the model's raw JSON reply for the recording."""
        ...


def unfence(raw: str) -> str:
    """The JSON inside a markdown code fence, which a model asked for bare JSON may still add."""
    match = _CODE_FENCE.match(raw or "")
    return match.group(1) if match else raw


def parse_verdict(raw: str, model: str) -> JudgeResult:
    try:
        result = json.loads(unfence(raw))
    except (json.JSONDecodeError, TypeError) as exc:
        raise VoiceJudgeError(f"judge returned non-JSON output: {raw[:200]!r}") from exc
    if not isinstance(result, dict):
        raise VoiceJudgeError(f"judge returned no pass verdict: {raw[:200]!r}")

    # ``pass`` is required by the schema, so its absence means this is not a verdict; defaulting
    # it either way would invent one.
    verdict = result.get("pass")
    if not isinstance(verdict, bool):
        raise VoiceJudgeError(f"judge returned no pass verdict: {raw[:200]!r}")

    transcript = [
        SpokenTurn(speaker=str(t.get("speaker", "")).lower(), text=str(t.get("text", "")).strip())
        for t in result.get("transcript", [])
        if isinstance(t, dict) and str(t.get("text", "")).strip()
    ]
    errors = [_finding(e) for e in result.get("errors", [])]
    return JudgeResult(transcript=transcript, passed=verdict, errors=errors, model=model)


def _finding(error: Any) -> JudgeFinding:
    if isinstance(error, dict):
        turn = error.get("turn")
        return JudgeFinding(
            message=str(error.get("message", "")),
            turn=turn if isinstance(turn, int) and not isinstance(turn, bool) else None,
        )
    return JudgeFinding(message=str(error), turn=None)
