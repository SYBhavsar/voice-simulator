"""Shared judge contract: what a provider receives and what it must return."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.rubric import CriterionResult, Rubric, roll_up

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
    rubric: Rubric | None = None


@dataclass(frozen=True)
class SpokenTurn:
    speaker: str
    text: str


@dataclass(frozen=True)
class JudgeFinding:
    message: str
    turn: int | None
    rule: str | None = None  # the criterion that failed, in rubric mode


@dataclass(frozen=True)
class JudgeResult:
    transcript: list[SpokenTurn]
    passed: bool
    errors: list[JudgeFinding] = field(default_factory=list)
    model: str = ""
    # Per-criterion verdicts, when the rule has a rubric; ``passed`` is then rolled up from them.
    criteria: list[CriterionResult] | None = None


class JudgeProvider(Protocol):
    def __call__(
        self, *, file_path: str, call_id: str, prompt: str, model: str, rubric: Rubric | None = None
    ) -> str:
        """Return the model's raw JSON reply for the recording."""
        ...


def unfence(raw: str) -> str:
    """The JSON inside a markdown code fence, which a model asked for bare JSON may still add."""
    match = _CODE_FENCE.match(raw or "")
    return match.group(1) if match else raw


def parse_verdict(raw: str, model: str, rubric: Rubric | None = None) -> JudgeResult:
    try:
        result = json.loads(unfence(raw))
    except (json.JSONDecodeError, TypeError) as exc:
        raise VoiceJudgeError(f"judge returned non-JSON output: {raw[:200]!r}") from exc
    if not isinstance(result, dict):
        raise VoiceJudgeError(f"judge returned no pass verdict: {raw[:200]!r}")

    transcript = _parse_transcript(result)
    if rubric is not None:
        return _parse_rubric_verdict(result, transcript, rubric, model, raw)

    # ``pass`` is required by the schema, so its absence means this is not a verdict; defaulting
    # it either way would invent one.
    verdict = result.get("pass")
    if not isinstance(verdict, bool):
        raise VoiceJudgeError(f"judge returned no pass verdict: {raw[:200]!r}")

    errors = [_finding(e) for e in result.get("errors", [])]
    return JudgeResult(transcript=transcript, passed=verdict, errors=errors, model=model)


def _parse_transcript(result: dict[str, Any]) -> list[SpokenTurn]:
    return [
        SpokenTurn(speaker=str(t.get("speaker", "")).lower(), text=str(t.get("text", "")).strip())
        for t in result.get("transcript", [])
        if isinstance(t, dict) and str(t.get("text", "")).strip()
    ]


def _parse_rubric_verdict(
    result: dict[str, Any], transcript: list[SpokenTurn], rubric: Rubric, model: str, raw: str
) -> JudgeResult:
    """Per-criterion verdicts, rolled up in code. A criterion the judge did not score makes the reply
    not a verdict: skipping it would read as a pass."""
    scored: dict[str, CriterionResult] = {}
    for item in result.get("criteria", []):
        if not isinstance(item, dict) or not isinstance(item.get("passed"), bool):
            continue
        cid = str(item.get("id", ""))
        turn = item.get("turn")
        scored[cid] = CriterionResult(
            id=cid, passed=item["passed"], evidence=str(item.get("evidence", "")).strip(),
            turn=turn if isinstance(turn, int) and not isinstance(turn, bool) else None,
        )
    missing = [c.id for c in rubric.criteria if c.id not in scored]
    if missing:
        raise VoiceJudgeError(f"judge did not score criteria {missing}: {raw[:200]!r}")

    results = [scored[c.id] for c in rubric.criteria]  # rubric order; ids the rubric lacks are dropped
    by_id = {c.id: c for c in rubric.criteria}
    errors = [
        JudgeFinding(message=r.evidence or by_id[r.id].description, turn=r.turn, rule=r.id)
        for r in results
        if not r.passed
    ]
    return JudgeResult(
        transcript=transcript, passed=roll_up(rubric, results), errors=errors, model=model, criteria=results
    )


def _finding(error: Any) -> JudgeFinding:
    if isinstance(error, dict):
        turn = error.get("turn")
        return JudgeFinding(
            message=str(error.get("message", "")),
            turn=turn if isinstance(turn, int) and not isinstance(turn, bool) else None,
        )
    return JudgeFinding(message=str(error), turn=None)
