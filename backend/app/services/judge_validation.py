"""Measuring the judge against human labels: store the labels, re-judge the labelled calls several
times, and report per-criterion agreement and stability."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    EvalRuleVersion,
    GoldenLabel,
    JudgeCalibration,
    JudgeCalibrationResult,
)
from app.rubric import CriterionResult, Rubric, parse_rubric, roll_up
from app.schemas.judge_validation import CriterionReport, OverallReport
from app.services.judge_stats import MIN_KAPPA, MIN_LABELS, Item, criterion_stats
from app.services.rules import VoiceJudgeRule, get_voice_judge_rule
from app.services.voice_calls import find_voice_call
from app.services.voice_runner import judge_recording

logger = logging.getLogger(__name__)

__all__ = ["MIN_KAPPA", "MIN_LABELS"]


class ValidationError(Exception):
    """The request cannot be carried out as asked; the message is for the caller."""


def active_rubric(session: Session, org_id: int) -> tuple[VoiceJudgeRule, Rubric]:
    rule = get_voice_judge_rule(session, org_id)
    if rule is None or rule.agent.rubric is None:
        raise ValidationError("Judge validation needs an active voice judge with a rubric.")
    return rule, rule.agent.rubric


def save_labels(
    session: Session, org_id: int, call_id: str, labels: dict[str, bool], labeled_by: str, note: str | None
) -> None:
    """Replace this call's human labels for the given criteria."""
    _, rubric = active_rubric(session, org_id)
    unknown = sorted(set(labels) - {c.id for c in rubric.criteria})
    if unknown:
        raise ValidationError(f"Unknown criteria for the active rubric: {unknown}")
    call = find_voice_call(session, org_id, call_id)
    if call is None:
        raise ValidationError("Call not found")
    if not call.has_recording:
        raise ValidationError("Only calls with a recording can be labelled: the judge must be able to hear them.")

    now = datetime.now(UTC)
    existing = {
        row.criterion_id: row
        for row in session.scalars(
            select(GoldenLabel).where(GoldenLabel.organization_id == org_id, GoldenLabel.call_id == call_id)
        )
    }
    for criterion_id, passed in labels.items():
        row = existing.get(criterion_id)
        if row is None:
            session.add(
                GoldenLabel(
                    organization_id=org_id, call_id=call_id, criterion_id=criterion_id, passed=passed,
                    labeled_by=labeled_by, note=note, created_at=now, updated_at=now,
                )
            )
        else:
            row.passed, row.labeled_by, row.note, row.updated_at = passed, labeled_by, note, now
    session.commit()


def delete_labels(session: Session, org_id: int, call_id: str) -> int:
    result = session.execute(
        delete(GoldenLabel).where(GoldenLabel.organization_id == org_id, GoldenLabel.call_id == call_id)
    )
    session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def labels_by_call(session: Session, org_id: int) -> dict[str, dict[str, GoldenLabel]]:
    grouped: dict[str, dict[str, GoldenLabel]] = {}
    for row in session.scalars(
        select(GoldenLabel).where(GoldenLabel.organization_id == org_id).order_by(GoldenLabel.id)
    ):
        grouped.setdefault(row.call_id, {})[row.criterion_id] = row
    return grouped


def start_calibration(session: Session, org_id: int, repeats: int) -> tuple[JudgeCalibration, VoiceJudgeRule]:
    """Open a calibration over every labelled call, measuring the judge as configured right now."""
    rule, rubric = active_rubric(session, org_id)
    ids = {c.id for c in rubric.criteria}
    calls = [cid for cid, rows in labels_by_call(session, org_id).items() if set(rows) & ids]
    if not calls:
        raise ValidationError("No labelled calls yet. Label some calls first.")
    now = datetime.now(UTC)
    calibration = JudgeCalibration(
        organization_id=org_id, rule_id=rule.rule_id, rule_version=rule.version, provider=rule.agent.provider,
        model=rule.agent.model, repeats=repeats, status="running", total_calls=len(calls), errored_calls=0,
        started_at=now,
    )
    session.add(calibration)
    session.commit()
    return calibration, rule


def execute_calibration(
    factory: sessionmaker[Session], org_id: int, calibration_id: int, rule: VoiceJudgeRule
) -> None:
    """Judge each labelled call ``repeats`` times and record the votes beside the human labels."""
    with factory() as session:
        calibration = session.get(JudgeCalibration, calibration_id)
        if calibration is None:
            return
        rubric = rule.agent.rubric
        try:
            assert rubric is not None
            wanted = {c.id for c in rubric.criteria}
            for call_id, labels in labels_by_call(session, org_id).items():
                labelled = {cid: row.passed for cid, row in labels.items() if cid in wanted}
                if not labelled:
                    continue
                if not _record_call(session, calibration, rule, call_id, labelled):
                    calibration.errored_calls += 1
            calibration.status = "completed"
        except Exception:
            logger.exception("Judge calibration %d failed", calibration_id)
            calibration.status = "failed"
        calibration.completed_at = datetime.now(UTC)
        session.commit()


def _record_call(
    session: Session, calibration: JudgeCalibration, rule: VoiceJudgeRule, call_id: str, labelled: dict[str, bool]
) -> bool:
    """False when the call could not be judged; a partial set of repeats is never recorded."""
    call = find_voice_call(session, calibration.organization_id, call_id)
    votes = dict.fromkeys(labelled, 0)
    try:
        for _ in range(calibration.repeats):
            result = judge_recording(call_id, call.recording_path if call else None, rule.agent)
            by_id = {r.id: r for r in result.criteria or []}
            for criterion_id in votes:
                votes[criterion_id] += int(by_id[criterion_id].passed)
    except Exception as exc:  # one bad call must not sink the calibration
        logger.warning("Calibration %d: call %s not judged: %s", calibration.id, call_id, exc)
        return False
    for criterion_id, passed in labelled.items():
        session.add(
            JudgeCalibrationResult(
                calibration_id=calibration.id, call_id=call_id, criterion_id=criterion_id, human_passed=passed,
                judge_pass_votes=votes[criterion_id], repeats=calibration.repeats,
            )
        )
    session.commit()
    return True


def calibration_report(
    session: Session, calibration: JudgeCalibration
) -> tuple[list[CriterionReport], OverallReport | None]:
    rows = list(
        session.scalars(
            select(JudgeCalibrationResult)
            .where(JudgeCalibrationResult.calibration_id == calibration.id)
            .order_by(JudgeCalibrationResult.id)
        )
    )
    version = session.scalars(
        select(EvalRuleVersion).where(
            EvalRuleVersion.rule_id == calibration.rule_id, EvalRuleVersion.version == calibration.rule_version
        )
    ).first()
    rubric = parse_rubric(version.definition) if version else None
    meta = {c.id: c for c in rubric.criteria} if rubric else {}

    items: dict[str, list[Item]] = {}
    for r in rows:
        items.setdefault(r.criterion_id, []).append(Item(r.human_passed, r.judge_pass_votes, r.repeats))
    reports = [
        CriterionReport(
            criterion_id=cid, severity=meta[cid].severity.value if cid in meta else None,
            group=meta[cid].group if cid in meta else None, **vars(criterion_stats(list_)),
        )
        for cid, list_ in items.items()
    ]
    return reports, _overall(rows, rubric)


def _overall(rows: list[JudgeCalibrationResult], rubric: Rubric | None) -> OverallReport | None:
    if rubric is None:
        return None
    per_call: dict[str, list[JudgeCalibrationResult]] = {}
    for r in rows:
        per_call.setdefault(r.call_id, []).append(r)
    agree = false_pass = false_fail = counted = 0
    for results in per_call.values():
        if {r.criterion_id for r in results} != {c.id for c in rubric.criteria}:
            continue  # the human did not label the whole rubric, so there is no call-level truth
        judged: list[CriterionResult] = []
        decided = True
        for r in results:
            failed = Item(r.human_passed, r.judge_pass_votes, r.repeats).judge_failed
            if failed is None:
                decided = False
                break
            judged.append(CriterionResult(r.criterion_id, not failed, None, ""))
        if not decided:
            continue
        human = roll_up(rubric, [CriterionResult(r.criterion_id, r.human_passed, None, "") for r in results])
        judge = roll_up(rubric, judged)
        counted += 1
        agree += int(human == judge)
        false_pass += int(judge and not human)
        false_fail += int(human and not judge)
    return OverallReport(
        calls=counted, agreement=round(agree / counted, 3) if counted else None,
        false_passes=false_pass, false_fails=false_fail,
    )
