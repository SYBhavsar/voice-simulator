"""Seed the demo: the org user and the starter scenarios.

Calls are not seeded: GAF is the system of record for them (see ``app/gaf``). Run with ``uv run python -m app.seed``.
Idempotent: rows that already exist are left alone.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_session_factory
from app.models import User
from app.services.simulation import seed_scenarios


def _ensure_user(session: Session) -> int:
    settings = get_settings()
    if session.get(User, settings.demo_user_id) is None:
        session.add(User(id=settings.demo_user_id, name=settings.demo_user_name))
        session.commit()
    return settings.demo_user_id


def seed() -> None:
    settings = get_settings()
    with get_session_factory()() as session:
        _ensure_user(session)
        print(f"simulation scenarios added: {seed_scenarios(session, settings.demo_org_id)}")


if __name__ == "__main__":
    seed()
