"""Stand-in for the source's auth and multi-tenancy: one fixed org and one fake user, no login."""

from __future__ import annotations

from dataclasses import dataclass

from app.config import get_settings


@dataclass(frozen=True)
class CurrentUser:
    id: int
    name: str
    organization_id: int


def get_current_user() -> CurrentUser:
    settings = get_settings()
    return CurrentUser(id=settings.demo_user_id, name=settings.demo_user_name, organization_id=settings.demo_org_id)
