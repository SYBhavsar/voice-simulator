"""Turn an evaluated production call into a test case, keeping a link back to the call. Read-only on the call."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SimulationScenario, VoiceEval
from app.services.simulation import SimulationValidationError
from app.services.voice_calls import find_voice_call


class CallNotFoundError(Exception):
    """There is no such call in this organization."""


def _unique_key(session: Session, org_id: int, call_id: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", f"promoted_{call_id}".lower()).strip("_")[:56]
    taken = set(session.scalars(select(SimulationScenario.key).where(SimulationScenario.organization_id == org_id)))
    key, n = base, 1
    while key in taken:
        n += 1
        key = f"{base}_{n}"
    return key


def _shorten(text: str, limit: int = 120) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _customer_lines(transcript: list[dict[str, Any]]) -> list[str]:
    """What the customer said. The evaluator stores turns as role "user"/"bot" with the words in "content";
    "speaker" ("customer"/"agent") with "text" is accepted too."""
    lines: list[str] = []
    for turn in transcript:
        who = turn.get("role") or turn.get("speaker")
        words = turn.get("content") or turn.get("text")
        if who in ("user", "customer") and words:
            lines.append(str(words))
    return lines


def promote_call(session: Session, org_id: int, call_id: str) -> tuple[SimulationScenario, bool]:
    """The case for this call, and whether this call created it. Promoting twice returns the same case."""
    if find_voice_call(session, org_id, call_id) is None:
        raise CallNotFoundError(call_id)
    existing = session.scalars(
        select(SimulationScenario).where(
            SimulationScenario.organization_id == org_id, SimulationScenario.source_call_id == call_id
        )
    ).first()
    if existing is not None:
        return existing, False

    verdict = session.scalars(
        select(VoiceEval)
        .where(VoiceEval.organization_id == org_id, VoiceEval.call_id == call_id)
        .order_by(VoiceEval.id.desc())
    ).first()
    if verdict is None or not verdict.transcript:
        raise SimulationValidationError("This call has not been evaluated yet, so there is no transcript to promote.")
    script = _customer_lines(verdict.transcript)
    if not script:
        raise SimulationValidationError("The transcript has no customer turns to build a test case from.")

    row = SimulationScenario(
        organization_id=org_id, key=_unique_key(session, org_id, call_id), title=f"Replay of call {call_id}",
        persona="The caller from a real production call, replayed against a new agent version.",
        goal=f"Get what the caller wanted: {_shorten(script[0])}", user_script=script,
        expected_tool_calls=[], forbidden_tool_calls=[], mocked_tools=[], adversarial=False,
        character="orig", replay_mode="strict",
        source_call_id=call_id, origin_findings=list((verdict.judge_verdict or {}).get("errors") or []),
        created_at=datetime.now(UTC),
    )
    session.add(row)
    session.commit()
    return row, True
