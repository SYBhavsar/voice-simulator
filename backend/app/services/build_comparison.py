"""Compare two simulated runs of different agent builds over the same cases, and gate a release on it."""

from __future__ import annotations

from collections import defaultdict
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SimulatedCall, SimulationScenario, VoiceEvalRun, VoiceEvalRunResult
from app.schemas.simulation import BuildComparison, CaseComparison, Gate, MetricDelta, Unmatched
from app.services.runs import metric_summary
from app.services.simulation import SIMULATED, SimulationValidationError, serialize_run


def _load_run(session: Session, org_id: int, run_id: int) -> VoiceEvalRun:
    run = session.scalars(
        select(VoiceEvalRun).where(VoiceEvalRun.id == run_id, VoiceEvalRun.organization_id == org_id)
    ).first()
    if run is None or run.source != SIMULATED:
        raise SimulationValidationError(f"Run {run_id} is not a simulated run in this organization.")
    return run


def _verdicts(session: Session, run_id: int) -> tuple[dict[str, list[bool]], dict[str, str], set[int]]:
    """Judge verdicts per scenario key (judged calls only), scenario titles, and the rule versions used."""
    titles = {c.call_id: (c.scenario_key, c.scenario_title) for c in session.scalars(
        select(SimulatedCall).where(SimulatedCall.run_id == run_id)
    )}
    by_case: dict[str, list[bool]] = defaultdict(list)
    names: dict[str, str] = {}
    versions: set[int] = set()
    for result in session.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id)):
        key, title = titles.get(result.call_id, (None, None))
        if key is None or title is None:
            continue
        names[key] = title
        if result.rule_version is not None:
            versions.add(result.rule_version)
        if result.passed is not None:
            by_case[key].append(result.passed)
    return by_case, names, versions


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
    max_regressions: int, min_pass_rate: float, override: bool,
) -> BuildComparison:
    baseline = _load_run(session, org_id, baseline_run_id)
    candidate = _load_run(session, org_id, candidate_run_id)
    base_by, base_titles, base_versions = _verdicts(session, baseline.id)
    cand_by, cand_titles, cand_versions = _verdicts(session, candidate.id)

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
        gate=Gate(verdict="block" if reasons else "pass", reasons=reasons),
    )
