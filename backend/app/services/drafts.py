"""Generated draft cases: made from text, then kept or discarded by a person. A draft is a scenario row with
``draft`` set; it is invisible to the case list, suites, estimates and runs until it is approved."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import SimulationScenario
from app.schemas.simulation import (
    Conditions,
    DraftOut,
    GeneratedCase,
    GeneratedCases,
    GeneratePreviewRequest,
    GenerateRequest,
)
from app.services.duplicates import find_duplicate, kept_cases
from app.services.simulation import scenario_to_out
from app.simulation.generator import generate_chunked, generate_drafts


class DraftNotFoundError(Exception):
    """There is no such draft in this organization (it may already have been kept)."""


def draft_to_out(row: SimulationScenario) -> DraftOut:
    return DraftOut(**scenario_to_out(row).model_dump(), origin=row.origin)


def _drafts(session: Session, org_id: int, ids: list[int] | None = None) -> list[SimulationScenario]:
    query = select(SimulationScenario).where(
        SimulationScenario.organization_id == org_id, SimulationScenario.draft.is_(True)
    )
    if ids is not None:
        query = query.where(SimulationScenario.id.in_(ids))
    return list(session.scalars(query.order_by(SimulationScenario.id)))


def list_drafts(session: Session, org_id: int) -> list[SimulationScenario]:
    return _drafts(session, org_id)


def create_drafts(session: Session, org_id: int, request: GenerateRequest) -> list[SimulationScenario]:
    specs = generate_drafts(
        get_settings().generator_provider, request.source, request.text, request.count, request.vary
    )
    taken = set(session.scalars(select(SimulationScenario.key).where(SimulationScenario.organization_id == org_id)))
    now = datetime.now(UTC)
    rows: list[SimulationScenario] = []
    for spec in specs:
        key, n = spec.slug, 1
        while key in taken:
            n += 1
            key = f"{spec.slug}_{n}"
        taken.add(key)
        rows.append(SimulationScenario(
            organization_id=org_id, key=key, title=spec.title, persona=spec.persona, goal=spec.goal,
            user_script=spec.user_script, expected_tool_calls=[], forbidden_tool_calls=[], mocked_tools=[],
            adversarial=spec.adversarial, conditions=Conditions(**spec.conditions).model_dump(),
            character=spec.character, tags=["generated"], draft=True, origin=spec.origin, created_at=now,
        ))
    session.add_all(rows)
    session.commit()
    return rows


def approve_drafts(session: Session, org_id: int, ids: list[int]) -> list[SimulationScenario]:
    """Keep these drafts as cases, in the order asked. All or nothing: one unknown id changes nothing."""
    found = {row.id: row for row in _drafts(session, org_id, ids)}
    missing = [i for i in dict.fromkeys(ids) if i not in found]
    if missing:
        raise DraftNotFoundError(f"No draft with id {missing[0]}; it may already have been kept or discarded.")
    for row in found.values():
        row.draft = False
    session.commit()
    return [found[i] for i in dict.fromkeys(ids)]


def discard_draft(session: Session, org_id: int, draft_id: int) -> None:
    rows = _drafts(session, org_id, [draft_id])
    if not rows:
        raise DraftNotFoundError(f"No draft with id {draft_id}.")
    session.delete(rows[0])
    session.commit()


def preview_drafts(session: Session, org_id: int, request: GeneratePreviewRequest) -> GeneratedCases:
    """Cases made from text for a person to review. Nothing is saved; each is checked against the existing cases."""
    made = generate_chunked(
        get_settings().generator_provider, request.source, request.text, request.count, request.vary,
        tuple(request.tools),
    )
    existing = kept_cases(session, org_id)
    taken = {row.key for row in existing}
    cases: list[GeneratedCase] = []
    for spec in made.specs:
        key, n = spec.slug, 1
        while key in taken:
            n += 1
            key = f"{spec.slug}_{n}"
        taken.add(key)
        cases.append(GeneratedCase(
            key=key, title=spec.title, persona=spec.persona, goal=spec.goal, user_script=spec.user_script,
            expected_tool_calls=[
                {"name": t["name"], "arguments": t.get("arguments", {})} for t in spec.expected_tool_calls
            ],
            forbidden_tool_calls=list(spec.forbidden_tool_calls),
            mocked_tools=[{"name": m["name"], "response": m["response"]} for m in spec.mocked_tools],
            conditions=Conditions(**spec.conditions), character=spec.character, adversarial=spec.adversarial,
            tags=["generated"], expected_behaviour=spec.expected_behaviour, origin=spec.origin,
            duplicate_of=find_duplicate(existing, spec.title, spec.user_script),
        ))
    return GeneratedCases(
        drafts=cases, requested=made.requested, generated=len(cases), chunks=made.chunks,
        shortfall_reason=made.shortfall_reason,
    )
