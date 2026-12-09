"""Seed the demo: the org user, the judge rule, the starter scenarios and their demo recordings.

Calls are not seeded: GAF is the system of record for them (see ``app/gaf``). Run with ``uv run python -m app.seed``.
Idempotent: rows that already exist are left alone.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_session_factory
from app.models import User
from app.services.recordings import import_recordings, recordings_folder, write_demo_recordings
from app.services.rules import seed_default_rule
from app.services.simulation import DEFAULT_SCENARIOS, seed_scenarios


def _ensure_user(session: Session) -> int:
    settings = get_settings()
    if session.get(User, settings.demo_user_id) is None:
        session.add(User(id=settings.demo_user_id, name=settings.demo_user_name))
        session.commit()
    return settings.demo_user_id


def seed() -> None:
    settings = get_settings()
    with get_session_factory()() as session:
        user_id = _ensure_user(session)
        created = seed_default_rule(session, settings.demo_org_id, user_id, rubric=True)
        print(f"voice judge rule: {'created' if created else 'already present'}")
        print(f"simulation scenarios added: {seed_scenarios(session, settings.demo_org_id)}")
        write_demo_recordings(recordings_folder(), DEFAULT_SCENARIOS)
        result = import_recordings(session, settings.demo_org_id)
        print(f"demo recordings imported: {result.imported}")


if __name__ == "__main__":
    seed()
