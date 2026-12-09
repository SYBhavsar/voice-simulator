"""The read-only connection to GAF's database."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


class GafNotConfigured(RuntimeError):
    """GAF_DB_URL (or GAF_ORG_ID) is not set, so there is no source of calls."""


def make_gaf_engine(url: str) -> Engine:
    """An engine that cannot write: the session is read-only on MySQL and ``query_only`` on SQLite (tests)."""
    sqlite = url.startswith("sqlite")
    engine = create_engine(url, pool_pre_ping=True, connect_args={"check_same_thread": False} if sqlite else {})

    @event.listens_for(engine, "connect")
    def _read_only(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA query_only=ON" if sqlite else "SET SESSION TRANSACTION READ ONLY")
        cursor.close()

    return engine


@lru_cache
def _factory(url: str) -> sessionmaker[Session]:
    return sessionmaker(make_gaf_engine(url), expire_on_commit=False)


def get_gaf_session_factory() -> sessionmaker[Session]:
    url = get_settings().gaf_db_url
    if not url:
        raise GafNotConfigured("GAF_DB_URL is not set: voice-evals reads calls from GAF's database")
    return _factory(url)


def get_gaf_session() -> Iterator[Session]:
    with get_gaf_session_factory()() as session:
        yield session
