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
from app.asr.base import AsrError
from app.asr.factory import transcribe
from app.audio import AudioError
from app.config import get_settings
from app.conversation import Conversation, Source
from app.judge.base import AgentConfig, JudgeFinding, JudgeResult, VoiceJudgeError
from app.judge.factory import run_voice_judge
from app.metrics import Group, Method, MetricScore, Status, default_registry
from app.models import VoiceEval
from app.rubric import Rubric
from app.services.rules import VoiceJudgeRule, get_voice_judge_rule
from app.services.voice_calls import find_voice_call

logger = logging.getLogger(__name__)


class VoiceEvalError(Exception):
    """This call cannot be evaluated; recorded against the row instead of a verdict."""


@dataclass(frozen=True)
class Outcome:
    status: str  # passed | failed | errored | skipped
    finding_count: int = 0
    error: str | None = None
    # What judged the call and what it found, frozen into the run's result row.
    rule_id: int | None = None
    rule_version: int | None = None
    prompt_hash: str | None = None
    judge_provider: str | None = None
    judge_model: str | None = None
    findings: list[dict[str, Any]] | None = None
    turn_count: int = 0
    metrics: tuple[MetricScore, ...] = ()
    criteria: list[dict[str, Any]] | None = None


def _judged_by(rule: VoiceJudgeRule) -> dict[str, Any]:
    return {
        "rule_id": rule.rule_id, "rule_version": rule.version, "prompt_hash": rule.prompt_hash,
        "judge_provider": rule.agent.provider, "judge_model": rule.agent.model,
    }


def evaluate_voice_call(
    session: Session, org_id: int, call_id: str, rule: VoiceJudgeRule | None = None
) -> Outcome:
    """Judge one call. A run passes the rule it started with, so an edit mid-run cannot split it
    across versions; without one, the org's currently active rule is used."""
    call = find_voice_call(session, org_id, call_id)
    if call is None:
        logger.warning("Voice eval: call_id=%s not found in this org", call_id)
        return Outcome("errored", error="call not found in this org")

    rule = rule or get_voice_judge_rule(session, org_id)
    if rule is None:
        logger.info("Voice eval: no active voice judge configured; skipping call_id=%s", call_id)
        return Outcome("skipped")
    return _evaluate(session, org_id, call_id, call.channel, call.recording_path, rule, None)


def evaluate_simulated_call(
    session: Session, org_id: int, call_id: str, recording_path: str | None, conversation: Conversation,
    rule: VoiceJudgeRule,
) -> Outcome:
    """Judge a simulated call. Its conversation is already known exactly (turns, timings, tool calls),
    so the metrics read it directly and no ASR is involved."""
    return _evaluate(session, org_id, call_id, "simulated", recording_path, rule, conversation)


def _evaluate(
    session: Session, org_id: int, call_id: str, channel: str, recording_path: str | None,
    rule: VoiceJudgeRule, conversation: Conversation | None,
) -> Outcome:
    now = datetime.now(UTC)
    fields: dict[str, Any] = {"channel": channel, "updated_at": now}

    try:
        result = judge_recording(call_id, recording_path, rule.agent)
    except VoiceEvalError as exc:
        _store(session, org_id, call_id, {**fields, "error": str(exc), "passed": None})
        return Outcome("errored", error=str(exc), **_judged_by(rule))
    except Exception as exc:
        message = f"judge failed: {exc}"
        _store(session, org_id, call_id, {**fields, "error": message, "passed": None})
        return Outcome("errored", error=message, **_judged_by(rule))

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
        return Outcome("errored", error=message, turn_count=0, **_judged_by(rule))

    findings = [_finding(e, len(transcript)) for e in result.errors]
    criteria = _criteria(result, rule.agent.rubric, len(transcript))
    verdict: dict[str, Any] = {"pass": result.passed, "errors": findings}
    if criteria is not None:
        verdict["criteria"] = criteria
    _store(session, org_id, call_id, {
        **fields,
        "judge_verdict": verdict,
        "judge_ran_at": now,
        "judge_model": result.model,
        "passed": result.passed,
        "error": None,
    })
    return Outcome(
        "passed" if result.passed else "failed", finding_count=len(findings), findings=findings,
        turn_count=len(transcript), criteria=criteria,
        metrics=(*_criterion_metrics(criteria), *_score_metrics(call_id, recording_path, conversation)),
        **_judged_by(rule),
    )


def _score_metrics(
    call_id: str, stored_path: str | None, known: Conversation | None = None
) -> tuple[MetricScore, ...]:
    """Metrics for the call: from the conversation when it is already known (a simulation), else from
    an ASR transcript of the recording. They are additive to the verdict, so a failure here leaves
    the call without metrics rather than without a verdict."""
    if known is not None:
        return tuple(default_registry.run(known))
    try:
        path = storage.resolve_audio(stored_path) if stored_path else None
    except AudioError as exc:
        logger.warning("Voice eval: no metrics for call_id=%s: %s", call_id, exc)
        return ()
    if path is None:
        return ()
    conversation = Conversation(call_id=call_id, source=Source.PRODUCTION, audio_path=str(path))
    try:
        conversation = transcribe(conversation, get_settings().asr_provider)
    except AsrError as exc:
        logger.warning("Voice eval: no ASR transcript for call_id=%s: %s", call_id, exc)
    except Exception:
        logger.exception("Voice eval: ASR failed for call_id=%s", call_id)
    return tuple(default_registry.run(conversation))


def judge_recording(call_id: str, stored_path: str | None, agent: AgentConfig) -> JudgeResult:
    if not stored_path:
        raise VoiceEvalError("call has no recording to judge")
    try:
        path = storage.resolve_audio(stored_path)
    except AudioError as exc:
        raise VoiceEvalError(str(exc)) from exc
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
    try:
        path = storage.resolve_audio(call.recording_path) if call and call.recording_path else None
    except AudioError:
        return 0.0  # the judge will report the unreadable file on the call itself
    if path is None:
        return 0.0
    size_mb = path.stat().st_size / (1024 * 1024)
    return 0.0 if size_mb > get_settings().max_recording_mb else size_mb


def _valid_turn(turn: int | None, turn_count: int) -> int | None:
    """``turn`` only if it points at a real turn of this transcript."""
    return turn if turn is not None and 1 <= turn <= turn_count else None


def _finding(error: JudgeFinding, turn_count: int) -> dict[str, Any]:
    """A judge error as a stored ``{message, turn}`` (plus ``rule`` when a rubric criterion raised it)."""
    finding: dict[str, Any] = {"message": error.message, "turn": _valid_turn(error.turn, turn_count)}
    if error.rule is not None:
        finding["rule"] = error.rule
    return finding


def _criteria(result: JudgeResult, rubric: Rubric | None, turn_count: int) -> list[dict[str, Any]] | None:
    """The per-criterion verdicts as stored, each carrying the severity and group it was judged under
    so the record stays readable if the rule is later edited."""
    if rubric is None or result.criteria is None:
        return None
    by_id = {c.id: c for c in rubric.criteria}
    return [
        {
            "id": r.id, "passed": r.passed, "turn": _valid_turn(r.turn, turn_count), "evidence": r.evidence,
            "severity": by_id[r.id].severity.value, "group": by_id[r.id].group,
        }
        for r in result.criteria
    ]


def _criterion_metrics(criteria: list[dict[str, Any]] | None) -> tuple[MetricScore, ...]:
    """Each criterion as a judge-method score (1 met, 0 not), so rubric results sit beside the
    measured metrics and aggregate the same way: a mean is that criterion's pass rate."""
    return tuple(
        MetricScore(
            metric=f"criterion:{c['id']}", group=Group(c["group"]), method=Method.JUDGE, status=Status.SCORED,
            value=1.0 if c["passed"] else 0.0, unit="ratio", detail=c["evidence"] or None,
        )
        for c in criteria or []
    )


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
