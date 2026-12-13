"""Spot a case that is probably one the org already has, so it is not added twice."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SimulationScenario
from app.schemas.simulation import DuplicateOf

SIMILAR = 0.8  # how alike two scripts must be (0 to 1) to be called the same case


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def find_duplicate(
    existing: list[SimulationScenario], title: str, user_script: list[str]
) -> DuplicateOf | None:
    """The existing case with the same title, or a script (nearly) the same as this one's."""
    wanted_title, wanted_script = _norm(title), _norm(" ".join(user_script))
    for row in existing:
        same_title = bool(wanted_title) and _norm(row.title) == wanted_title
        similar = bool(wanted_script) and SequenceMatcher(
            None, wanted_script, _norm(" ".join(row.user_script))
        ).ratio() >= SIMILAR
        if same_title or similar:
            return DuplicateOf(id=row.id, key=row.key, title=row.title)
    return None


def kept_cases(session: Session, org_id: int) -> list[SimulationScenario]:
    return list(session.scalars(
        select(SimulationScenario)
        .where(SimulationScenario.organization_id == org_id, SimulationScenario.draft.is_(False))
        .order_by(SimulationScenario.id)
    ))
