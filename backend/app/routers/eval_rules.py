from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_session
from app.deps import CurrentUser, get_current_user
from app.models import EvalRule, User
from app.schemas.eval_rule import (
    Creator,
    Deleted,
    EvalRuleList,
    EvalRuleOut,
    EvalRulePayload,
    SeedResult,
    to_iso,
)
from app.services.rules import VOICE_JUDGE, seed_default_rule

# Same path as the source, where the rules are shared with the chat evals; here only voice judges.
router = APIRouter(prefix="/api/v1/conversation-evals", tags=["Eval Rules"])

SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[CurrentUser, Depends(get_current_user)]


def _serialize(session: Session, row: EvalRule) -> EvalRuleOut:
    creator = session.get(User, row.created_by) if row.created_by is not None else None
    return EvalRuleOut(
        id=row.id, name=row.name, rule_type=row.rule_type, definition=row.definition, status=row.status,
        creator=Creator(name=creator.name) if creator else None,
        created_at=to_iso(row.created_at), updated_at=to_iso(row.updated_at),
    )


def _find(session: Session, user: CurrentUser, rule_id: int) -> EvalRule:
    row = session.scalars(
        select(EvalRule).where(
            EvalRule.id == rule_id, EvalRule.organization_id == user.organization_id,
            EvalRule.rule_type == VOICE_JUDGE,
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Rule not found")
    return row


@router.get("/rules")
def list_eval_rules(session: SessionDep, user: UserDep) -> EvalRuleList:
    rows = session.scalars(
        select(EvalRule)
        .where(EvalRule.organization_id == user.organization_id, EvalRule.rule_type == VOICE_JUDGE)
        .order_by(EvalRule.id.asc())
    )
    return EvalRuleList(rules=[_serialize(session, r) for r in rows])


@router.post("/rules")
def create_eval_rule(payload: EvalRulePayload, session: SessionDep, user: UserDep) -> EvalRuleOut:
    now = datetime.now(UTC)
    row = EvalRule(
        organization_id=user.organization_id, name=payload.name, rule_type=payload.rule_type,
        definition=payload.definition, status=payload.status, created_by=user.id,
        created_at=now, updated_at=now,
    )
    session.add(row)
    session.commit()
    return _serialize(session, row)


@router.post("/rules/seed-defaults")
def seed_default_eval_rules(session: SessionDep, user: UserDep) -> SeedResult:
    """Insert the starter voice judge (idempotent, matched by name)."""
    created = seed_default_rule(session, user.organization_id, user.id)
    return SeedResult(created=int(created), skipped=int(not created))


@router.put("/rules/{rule_id}")
def update_eval_rule(rule_id: int, payload: EvalRulePayload, session: SessionDep, user: UserDep) -> EvalRuleOut:
    row = _find(session, user, rule_id)
    row.name = payload.name
    row.rule_type = payload.rule_type
    row.definition = payload.definition
    row.status = payload.status
    row.updated_at = datetime.now(UTC)
    session.commit()
    return _serialize(session, row)


@router.post("/rules/{rule_id}/toggle")
def toggle_eval_rule(rule_id: int, session: SessionDep, user: UserDep) -> EvalRuleOut:
    row = _find(session, user, rule_id)
    row.status = "inactive" if row.status == "active" else "active"
    row.updated_at = datetime.now(UTC)
    session.commit()
    return _serialize(session, row)


@router.delete("/rules/{rule_id}")
def delete_eval_rule(rule_id: int, session: SessionDep, user: UserDep) -> Deleted:
    row = _find(session, user, rule_id)
    session.delete(row)
    session.commit()
    return Deleted(message="Rule deleted")
