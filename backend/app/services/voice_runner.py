"""Evaluate one voice call: send the recording itself to the judge.

The recording is judged as audio, not as a transcript: text cannot carry the tone, pace,
hesitation and dead air that decide whether a call went well. The judge returns the transcript it
heard along with its verdict.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.config import get_settings
from app.judge.base import AgentConfig, JudgeFinding, JudgeResult, VoiceJudgeError
from app.judge.factory import run_voice_judge
from app.models import VoiceEval
from app.services.rules import get_voice_judge_rule
from app.services.voice_calls import find_voice_call

logger = logging.getLogger(__name__)


class VoiceEvalError(Exception):
    """This call cannot be evaluated; recorded against the row instead of a verdict."""


@dataclass(frozen=True)
class Outcome:
    status: str  # passed | failed | errored | skipped
    finding_count: int = 0
    error: str | None = None


def evaluate_voice_call(session: Session, org_id: int, call_id: str) -> Outcome:
    call = find_voice_call(session, org_id, call_id)
    if call is None:
        logger.warning("Voice eval: call_id=%s not found in this org", call_id)
        return Outcome("errored", error="call not found in this org")

    rule = get_voice_judge_rule(session, org_id)
    if rule is None:
        logger.info("Voice eval: no active voice judge configured; skipping call_id=%s", call_id)
        return Outcome("skipped")

    now = datetime.now(UTC)
    fields: dict[str, Any] = {"channel": call.channel, "updated_at": now}

    try:
        result = _judge(call_id, call.recording_path, rule.agent)
    except VoiceEvalError as exc:
        _store(session, org_id, call_id, {**fields, "error": str(exc), "passed": None})
        return Outcome("errored", error=str(exc))
    except Exception as exc:
        message = f"judge failed: {exc}"
        _store(session, org_id, call_id, {**fields, "error": message, "passed": None})
        return Outcome("errored", error=message)

    transcript = [
        {"turn": i + 1, "role": "user" if t.speaker == "customer" else "bot", "content": t.text}
        for i, t in enumerate(result.transcript)
    ]
    # One model both heard the call and judged it, so the transcript's provenance is the judge's.
    fields.update({
        "transcript": transcript,
        "transcript_provider": rule.agent.provider,
        "transcript_model": result.model,
        "transcript_ran_at": now,
        "turn_count": len(transcript),
    })

    if not transcript:
        message = "recording produced no speech"
        _store(session, org_id, call_id, {**fields, "error": message, "passed": None})
        return Outcome("errored", error=message)

    findings = [_finding(e, len(transcript)) for e in result.errors]
    _store(session, org_id, call_id, {
        **fields,
        "judge_verdict": {"pass": result.passed, "errors": findings},
        "judge_ran_at": now,
        "judge_model": result.model,
        "passed": result.passed,
        "error": None,
    })
    return Outcome("passed" if result.passed else "failed", finding_count=len(findings))


def _judge(call_id: str, stored_path: str | None, agent: AgentConfig) -> JudgeResult:
    if not stored_path:
        raise VoiceEvalError("call has no recording to judge")
    path = storage.resolve(stored_path)
    if path is None:
        raise VoiceEvalError(f"recording file is missing from storage: {stored_path}")
    max_mb = get_settings().max_recording_mb
    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > max_mb:
        raise VoiceEvalError(f"recording is {size_mb:.1f} MB, above the {max_mb:g} MB limit")
    try:
        return run_voice_judge(str(path), call_id, agent)
    except VoiceJudgeError as exc:
        raise VoiceEvalError(str(exc)) from exc


def recording_mb(session: Session, org_id: int, call_id: str) -> float:
    """Size of the call's recording as the judge would read it; 0 when it will never be read."""
    call = find_voice_call(session, org_id, call_id)
    path = storage.resolve(call.recording_path) if call and call.recording_path else None
    if path is None:
        return 0.0
    size_mb = path.stat().st_size / (1024 * 1024)
    return 0.0 if size_mb > get_settings().max_recording_mb else size_mb


def _finding(error: JudgeFinding, turn_count: int) -> dict[str, Any]:
    """A judge error as a stored ``{message, turn}``, trusting ``turn`` only if it points at a real
    turn of this transcript."""
    turn = error.turn if error.turn is not None and 1 <= error.turn <= turn_count else None
    return {"message": error.message, "turn": turn}


def _store(session: Session, org_id: int, call_id: str, fields: dict[str, Any]) -> None:
    """One row per call (a unique constraint holds it): a rerun replaces the previous verdict."""
    row = session.scalars(
        select(VoiceEval).where(VoiceEval.organization_id == org_id, VoiceEval.call_id == call_id)
    ).first()
    if row is None:
        row = VoiceEval(organization_id=org_id, call_id=call_id, created_at=fields["updated_at"])
        session.add(row)
    # A rerun that errors must not leave the previous verdict looking current.
    row.judge_verdict = None
    row.judge_ran_at = None
    row.judge_model = None
    row.transcript = None
    row.turn_count = 0
    for attr, value in fields.items():
        setattr(row, attr, value)
    session.commit()
