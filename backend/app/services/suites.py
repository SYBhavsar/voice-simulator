"""Suites: named groups of cases. A case is in a suite when it carries that tag; adversarial and promoted
cases are always in their suite, so those two are derived rather than read from the stored tags."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SimulationScenario
from app.schemas.simulation import SuiteList, SuiteOut

BUILT_IN = ("smoke", "regression", "adversarial", "promoted")


def suites_of(row: SimulationScenario) -> set[str]:
    names = set(row.tags)
    if row.adversarial:
        names.add("adversarial")
    if row.source_call_id is not None:
        names.add("promoted")
    return names


def list_suites(session: Session, org_id: int) -> SuiteList:
    counts = dict.fromkeys(BUILT_IN, 0)
    rows = session.scalars(
        select(SimulationScenario).where(
            SimulationScenario.organization_id == org_id, SimulationScenario.draft.is_(False)
        )
    )
    for row in rows:
        for name in suites_of(row):
            counts[name] = counts.get(name, 0) + 1
    extra = sorted(name for name in counts if name not in BUILT_IN)
    return SuiteList(suites=[SuiteOut(name=n, count=counts[n], built_in=n in BUILT_IN) for n in (*BUILT_IN, *extra)])


def suite_case_ids(session: Session, org_id: int, name: str) -> list[int]:
    """The ids of every case in the suite; empty when the suite is unknown or has no cases."""
    rows = session.scalars(
        select(SimulationScenario)
        .where(SimulationScenario.organization_id == org_id, SimulationScenario.draft.is_(False))
        .order_by(SimulationScenario.id)
    )
    return [row.id for row in rows if name in suites_of(row)]
