"""How well a judge agrees with human labels. Pure arithmetic over (human label, judge votes)
pairs, kept apart from the database so it can be checked by hand.

The positive class is a *failure*: what matters is whether the judge catches the problems a human
saw (recall) and whether the problems it reports are real (precision).
"""

from __future__ import annotations

from dataclasses import dataclass

# A criterion's judge is trusted once it has enough labelled examples and agrees beyond chance.
MIN_LABELS = 5
MIN_KAPPA = 0.6


@dataclass(frozen=True)
class Item:
    human_passed: bool
    judge_pass_votes: int
    repeats: int

    @property
    def judge_fail_votes(self) -> int:
        return self.repeats - self.judge_pass_votes

    @property
    def judge_failed(self) -> bool | None:
        """The majority verdict; None on an exact tie, which is no verdict."""
        if self.judge_fail_votes * 2 > self.repeats:
            return True
        if self.judge_pass_votes * 2 > self.repeats:
            return False
        return None


@dataclass(frozen=True)
class CriterionStats:
    labels: int  # items compared, including ties
    ties: int
    true_failures: int  # human failed, judge failed
    false_failures: int  # human passed, judge failed
    missed_failures: int  # human failed, judge passed
    true_passes: int
    agreement: float | None
    precision: float | None
    recall: float | None
    kappa: float | None
    stability: float | None  # mean share of repeats agreeing with the majority
    flip_rate: float | None  # share of items where the repeats disagreed with each other
    reliable: bool


def _ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def criterion_stats(items: list[Item]) -> CriterionStats:
    tp = fp = fn = tn = ties = 0
    for item in items:
        failed = item.judge_failed
        if failed is None:
            ties += 1
        elif failed and not item.human_passed:
            tp += 1
        elif failed and item.human_passed:
            fp += 1
        elif not failed and not item.human_passed:
            fn += 1
        else:
            tn += 1

    decided = tp + fp + fn + tn
    kappa: float | None = None
    if decided:
        observed = (tp + tn) / decided
        expected = ((tp + fp) / decided) * ((tp + fn) / decided) + ((fn + tn) / decided) * ((fp + tn) / decided)
        # With one class throughout, chance agreement is total and kappa is undefined.
        kappa = round((observed - expected) / (1 - expected), 3) if expected < 1 else None

    stability = _ratio(
        sum(max(i.judge_pass_votes, i.judge_fail_votes) / i.repeats for i in items if i.repeats), len(items)
    )
    flip_rate = _ratio(sum(1 for i in items if 0 < i.judge_pass_votes < i.repeats), len(items))
    return CriterionStats(
        labels=len(items), ties=ties, true_failures=tp, false_failures=fp, missed_failures=fn, true_passes=tn,
        agreement=_ratio(tp + tn, decided), precision=_ratio(tp, tp + fp), recall=_ratio(tp, tp + fn),
        kappa=kappa, stability=stability, flip_rate=flip_rate,
        reliable=len(items) >= MIN_LABELS and kappa is not None and kappa >= MIN_KAPPA,
    )
