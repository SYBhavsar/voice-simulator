"""Compare two simulated runs of different agent builds over the same cases, and gate a release on it."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SimulatedCall, SimulationScenario, VoiceEvalRun, VoiceEvalRunResult
from app.schemas.simulation import BuildComparison, CaseComparison, Gate, MetricDelta, Unmatched
from app.services.builds import changes_between
from app.services.runs import metric_summary
from app.services.simulation import SIMULATED, SimulationValidationError, serialize_run


def _load_run(session: Session, org_id: int, run_id: int) -> VoiceEvalRun:
    run = session.scalars(
        select(VoiceEvalRun).where(VoiceEvalRun.id == run_id, VoiceEvalRun.organization_id == org_id)
    ).first()
    if run is None or run.source != SIMULATED:
        raise SimulationValidationError(f"Run {run_id} is not a simulated run in this organization.")
    return run


@dataclass
class _RunVerdicts:
    by_case: dict[str, list[bool]] = field(default_factory=lambda: defaultdict(list))
    titles: dict[str, str] = field(default_factory=dict)
    versions: set[int] = field(default_factory=set)
    human_cases: set[str] = field(default_factory=set)  # cases with a person's decision on some call
    overruled: int = 0  # calls where the person's verdict differs from the scorer's


def _verdicts(session: Session, run_id: int, use_human: bool) -> _RunVerdicts:
    """Verdicts per scenario key (judged calls only): a person's decision replaces the scorer's when
    ``use_human``. Also scenario titles and the rule versions used."""
    calls = {c.call_id: c for c in session.scalars(select(SimulatedCall).where(SimulatedCall.run_id == run_id))}
    out = _RunVerdicts()
    for result in session.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id)):
        call = calls.get(result.call_id)
        if call is None:
            continue
        key = call.scenario_key
        out.titles[key] = call.scenario_title
        if result.rule_version is not None:
            out.versions.add(result.rule_version)
        if result.passed is None:
            continue
        verdict = result.passed
        if call.human_review:
            human = call.human_review["verdict"] == "pass"
            out.human_cases.add(key)
            out.overruled += human != result.passed
            if use_human:
                verdict = human
        out.by_case[key].append(verdict)
    return out


def _rate(verdicts: list[bool] | None) -> float | None:
    return round(sum(verdicts) / len(verdicts), 3) if verdicts else None


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _change(base: float, cand: float) -> Literal["regression", "improvement", "unchanged"]:
    if cand < base:
        return "regression"
    return "improvement" if cand > base else "unchanged"


def compare_builds(
    session: Session, org_id: int, baseline_run_id: int, candidate_run_id: int, *,
    max_regressions: int, min_pass_rate: float, override: bool, use_human: bool = True,
) -> BuildComparison:
    baseline = _load_run(session, org_id, baseline_run_id)
    candidate = _load_run(session, org_id, candidate_run_id)
    base_run = _verdicts(session, baseline.id, use_human)
    cand_run = _verdicts(session, candidate.id, use_human)
    base_by, base_titles, base_versions = base_run.by_case, base_run.titles, base_run.versions
    cand_by, cand_titles, cand_versions = cand_run.by_case, cand_run.titles, cand_run.versions

    mismatch = bool(base_versions and cand_versions and base_versions != cand_versions)
    if mismatch and not override:
        raise SimulationValidationError(
            "These runs were scored with different judge rule versions "
            f"({sorted(base_versions)} vs {sorted(cand_versions)}), so the comparison is not like for like. "
            "Pass override=true to compare anyway."
        )

    quarantined = set(session.scalars(
        select(SimulationScenario.key).where(
            SimulationScenario.organization_id == org_id, SimulationScenario.quarantined.is_(True)
        )
    ))
    titles = {**base_titles, **cand_titles}
    shared = [k for k in base_by if k in cand_by]
    cases: list[CaseComparison] = []
    for key in shared:
        base_rate, cand_rate = _rate(base_by[key]), _rate(cand_by[key])
        assert base_rate is not None and cand_rate is not None
        cases.append(CaseComparison(
            scenario_key=key, scenario_title=titles[key], baseline_pass_rate=base_rate,
            candidate_pass_rate=cand_rate, change=_change(base_rate, cand_rate), quarantined=key in quarantined,
            human_involved=key in base_run.human_cases or key in cand_run.human_cases,
        ))
    counted = [c for c in cases if not c.quarantined]
    regressions = sum(1 for c in counted if c.change == "regression")
    improvements = sum(1 for c in counted if c.change == "improvement")

    base_mean = _mean([c.baseline_pass_rate for c in counted if c.baseline_pass_rate is not None])
    cand_mean = _mean([c.candidate_pass_rate for c in counted if c.candidate_pass_rate is not None])
    delta = round(cand_mean - base_mean, 3) if base_mean is not None and cand_mean is not None else None

    base_metrics = {m.metric: m.mean for m in metric_summary(session, baseline.id) if m.mean is not None}
    metric_deltas = [
        MetricDelta(metric=m.metric, unit=m.unit, baseline_mean=base_metrics[m.metric], candidate_mean=m.mean,
                    delta=round(m.mean - base_metrics[m.metric], 3))
        for m in metric_summary(session, candidate.id) if m.mean is not None and m.metric in base_metrics
    ]

    reasons: list[str] = []
    if regressions > max_regressions:
        reasons.append(f"{regressions} regression(s), more than the {max_regressions} allowed")
    if cand_mean is not None and cand_mean < min_pass_rate:
        reasons.append(f"pass rate {round(cand_mean * 100)}% is below the {round(min_pass_rate * 100)}% bar")

    return BuildComparison(
        baseline_run=serialize_run(session, baseline), candidate_run=serialize_run(session, candidate),
        cases=cases,
        unmatched=Unmatched(
            baseline_only=sorted(k for k in base_by if k not in cand_by),
            candidate_only=sorted(k for k in cand_by if k not in base_by),
        ),
        baseline_pass_rate=round(base_mean, 3) if base_mean is not None else None,
        candidate_pass_rate=round(cand_mean, 3) if cand_mean is not None else None,
        pass_rate_delta=delta, metric_deltas=metric_deltas, regressions=regressions,
        improvements=improvements, rule_version_mismatch=mismatch,
        use_human=use_human, baseline_overruled=base_run.overruled, candidate_overruled=cand_run.overruled,
        changes=changes_between(baseline, candidate),
        gate=Gate(verdict="block" if reasons else "pass", reasons=reasons),
    )
