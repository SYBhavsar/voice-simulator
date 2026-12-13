from __future__ import annotations

import wave
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.database import get_session, get_session_factory, make_engine
from app.gaf import db as gaf_db
from app.gaf.models import GafBase, GafPlaygroundCall, GafPlivoCall, GafWhatsappCall
from app.main import app
from app.models import EvalRule, User
from app.services.rules import default_definition

ORG = 1
GAF_ORG = 20  # GAF numbers its organizations on its own: never the same as voice-evals' ORG


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Test settings via the environment, which outranks any local .env the demo itself uses."""
    storage = tmp_path / "storage"
    storage.mkdir()
    for key, value in {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'test.db'}",
        "STORAGE_DIR": str(storage),
        # GAF is the system of record for calls: a second database holding its tables, whose recordings sit in the
        # same storage directory, so a stored relative path resolves for both.
        "GAF_DB_URL": f"sqlite:///{tmp_path / 'gaf.db'}",
        "GAF_ORG_ID": str(GAF_ORG),
        "GAF_STORAGE_DIR": str(storage),
        "DEFAULT_JUDGE_PROVIDER": "mock",  # the offline tests use fixed doubles; the real providers are the defaults
        "ASR_PROVIDER": "mock",
        "SIMULATOR_PROVIDER": "mock",
        "SIM_DUPLICATE_WINDOW_SECONDS": "0",  # tests repeat identical runs; the guard has its own tests
        "GENERATOR_PROVIDER": "mock",
        "GEMINI_API_KEY": "test-gemini-key",
        "OPENAI_API_KEY": "test-openai-key",
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    gaf_db._factory.cache_clear()
    gaf = create_engine(f"sqlite:///{tmp_path / 'gaf.db'}")
    GafBase.metadata.create_all(gaf)  # what GAF itself would have created
    gaf.dispose()
    yield get_settings()
    get_settings.cache_clear()
    gaf_db._factory.cache_clear()


@pytest.fixture
def factory(settings: Settings) -> Iterator[sessionmaker[Session]]:
    """A fresh database per test, built by the same migration the demo runs."""
    engine = make_engine(settings.database_url)
    with engine.begin() as connection:
        cfg = Config("alembic.ini")
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def db(factory: sessionmaker[Session]) -> Iterator[Session]:
    with factory() as session:
        session.add(User(id=1, name="Demo User"))
        session.commit()
        yield session


@pytest.fixture
def client(factory: sessionmaker[Session]) -> Iterator[TestClient]:
    def _session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_session_factory] = lambda: factory
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def write_wav(settings: Settings, name: str, seconds: float = 0.2) -> str:
    """A tiny valid WAV in storage; returns the storage-relative path a call row would hold."""
    target = settings.storage_dir / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(b"\x00\x00" * int(8000 * seconds))
    return name


def add_call(
    _db: Session | None, settings: Settings, call_id: str, *, channel: str = "plivo", recording: bool = True,
    path: str | None = None,
) -> str:
    """A call in GAF's database (written by a separate engine: voice-evals' own connection to GAF cannot write).
    ``path`` is the recording path GAF holds, when it is not the WAV written here."""
    path = path or (write_wav(settings, f"{call_id}.wav") if recording else None)
    engine = create_engine(settings.gaf_db_url)
    with Session(engine) as gaf:
        if channel == "plivo":
            gaf.add(GafPlivoCall(
                call_id=call_id, org_id=GAF_ORG, direction="inbound", customer_caller_id="+911",
                business_caller_id="+912", status="completed", agf_recording_path=path,
            ))
        elif channel == "whatsapp":
            gaf.add(GafWhatsappCall(
                call_id=call_id, org_id=GAF_ORG, direction="inbound", customer_caller_id="+911",
                business_caller_id="", status="completed", agf_recording_path=path,
            ))
        else:
            gaf.add(GafPlaygroundCall(call_id=call_id, org_id=GAF_ORG, channel=channel, recording_path=path))
        gaf.commit()
    engine.dispose()
    return call_id


def add_rule(db: Session, *, provider: str | None = None, status: str = "active") -> EvalRule:
    definition = default_definition()
    if provider:
        definition["agent"]["provider"] = provider  # type: ignore[index]
    rule = EvalRule(
        organization_id=ORG, name="voice-quality-judge", rule_type="voice_judge",
        definition=definition, status=status,
    )
    db.add(rule)
    db.commit()
    return rule
