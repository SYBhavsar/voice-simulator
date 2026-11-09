"""A person's decision on a scored simulated call. It lives on the simulated call, never on the eval rows."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SimulatedCall, VoiceEvalRunResult
from app.schemas.simulation import HumanReview, ReviewRequest

REVIEWABLE = ("passed", "failed")


class ReviewNotAllowedError(Exception):
    pass


def _find(session: Session, org_id: int, call_id: str) -> SimulatedCall | None:
    return session.scalars(
        select(SimulatedCall).where(SimulatedCall.organization_id == org_id, SimulatedCall.call_id == call_id)
    ).first()


def to_human(stored: dict[str, Any] | None, scorer_passed: bool | None) -> HumanReview | None:
    if not stored:
        return None
    return HumanReview(
        verdict=stored["verdict"], agree=(stored["verdict"] == "pass") == scorer_passed, reason=stored.get("reason"),
        note=stored.get("note"), reviewed_at=datetime.fromisoformat(stored["reviewed_at"]),
    )


def set_review(session: Session, org_id: int, call_id: str, body: ReviewRequest) -> HumanReview | None:
    """Record (or replace) the decision. None when the call is unknown."""
    call = _find(session, org_id, call_id)
    if call is None:
        return None
    result = session.scalars(
        select(VoiceEvalRunResult).where(
            VoiceEvalRunResult.run_id == call.run_id, VoiceEvalRunResult.call_id == call_id
        )
    ).first()
    if result is None or result.status not in REVIEWABLE:
        raise ReviewNotAllowedError("Only a call the scorer has passed or failed can be reviewed.")
    call.human_review = {
        "verdict": body.verdict, "reason": (body.reason or "").strip() or None,
        "note": (body.note or "").strip() or None, "reviewed_at": datetime.now(UTC).isoformat(),
    }
    session.commit()
    return to_human(call.human_review, result.passed)


def clear_review(session: Session, org_id: int, call_id: str) -> bool:
    call = _find(session, org_id, call_id)
    if call is None:
        return False
    call.human_review = None
    session.commit()
    return True
