"""A rubric: named criteria the judge scores one by one, and the rule that rolls them up into the
call's verdict. Judging per criterion, not as one overall opinion, lets results be trended by what
went wrong and keeps the pass/fail decision in code the rule's author controls."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"


GROUPS = ("accuracy", "experience")
DEFAULT_FAIL_ON = (Severity.CRITICAL, Severity.MAJOR)
_ID = re.compile(r"^[a-z][a-z0-9_]{1,62}$")


@dataclass(frozen=True)
class Criterion:
    id: str
    description: str
    severity: Severity
    group: str


@dataclass(frozen=True)
class Rubric:
    criteria: tuple[Criterion, ...]
    # A failed criterion of one of these severities fails the call; the rest are recorded only.
    fail_on: frozenset[Severity] = frozenset(DEFAULT_FAIL_ON)


@dataclass(frozen=True)
class CriterionResult:
    id: str
    passed: bool
    turn: int | None
    evidence: str


def parse_rubric(definition: dict[str, Any]) -> Rubric | None:
    """The rubric in a rule definition, or None when the rule has none. Raises ValueError when the
    rubric is present but malformed, so a bad rule is rejected on save, not discovered mid-run."""
    raw = definition.get("rubric")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("'rubric' must be an object")
    items = raw.get("criteria")
    if not isinstance(items, list) or not items:
        raise ValueError("'rubric.criteria' must be a non-empty list")

    criteria: list[Criterion] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("each criterion must be an object")
        cid = item.get("id")
        if not isinstance(cid, str) or not _ID.match(cid):
            raise ValueError(f"criterion id must be snake_case, got {cid!r}")
        if cid in seen:
            raise ValueError(f"duplicate criterion id '{cid}'")
        seen.add(cid)
        description = item.get("description")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"criterion '{cid}' needs a description")
        try:
            severity = Severity(item.get("severity", Severity.MAJOR))
        except ValueError:
            raise ValueError(f"criterion '{cid}': severity must be one of {[s.value for s in Severity]}") from None
        group = item.get("group", "experience")
        if group not in GROUPS:
            raise ValueError(f"criterion '{cid}': group must be one of {list(GROUPS)}")
        criteria.append(Criterion(id=cid, description=description.strip(), severity=severity, group=group))

    raw_fail_on = raw.get("fail_on", [s.value for s in DEFAULT_FAIL_ON])
    if not isinstance(raw_fail_on, list):
        raise ValueError("'rubric.fail_on' must be a list of severities")
    try:
        fail_on = frozenset(Severity(s) for s in raw_fail_on)
    except ValueError:
        raise ValueError(f"'rubric.fail_on' entries must be among {[s.value for s in Severity]}") from None
    return Rubric(criteria=tuple(criteria), fail_on=fail_on)


def roll_up(rubric: Rubric, results: list[CriterionResult]) -> bool:
    """The call passes unless a criterion whose severity is in ``fail_on`` failed."""
    severity = {c.id: c.severity for c in rubric.criteria}
    return not any(not r.passed and severity[r.id] in rubric.fail_on for r in results)


def rubric_contract(rubric: Rubric) -> str:
    lines = "\n".join(
        f"- {c.id} ({c.severity.value}): {c.description}" for c in rubric.criteria
    )
    return (
        "\n\nYou are given the call's audio. Judge what you hear, including how it was said: pace, "
        "interruptions, hesitation, dead air, and whether the agent's tone suited the moment.\n\n"
        'Return the transcript you heard as "transcript": consecutive turns, verbatim, in the language and '
        "script actually spoken, each labelled 'customer' or 'agent'. Do not translate or transliterate it.\n\n"
        'Then score EVERY criterion below, once each, in "criteria". For each, set "passed" to true when '
        'the agent met it and false when it did not; set "turn" to the 1-based index of the transcript turn '
        'where a failure occurs (or null); and give one sentence of "evidence" for what you heard.\n\n'
        f"Criteria:\n{lines}"
    )


def rubric_response_schema() -> dict[str, Any]:
    return {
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
            "criteria": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "id": {"type": "STRING"},
                        "passed": {"type": "BOOLEAN"},
                        "turn": {"type": "INTEGER", "nullable": True},
                        "evidence": {"type": "STRING"},
                    },
                    "required": ["id", "passed", "evidence"],
                },
            },
        },
        "required": ["transcript", "criteria"],
    }


RUBRIC_OPENAI_JSON_SHAPE = (
    "\n\nReply with only a JSON object, and no other text, of exactly this shape: "
    '{"transcript": [{"speaker": "customer" or "agent", "text": "..."}], '
    '"criteria": [{"id": "<criterion id>", "passed": true or false, '
    '"turn": the 1-based turn number, or null, "evidence": "..."}]}'
)
