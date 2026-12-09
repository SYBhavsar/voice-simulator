"""The GAF reader against a real database holding GAF's tables (SQLite here; MySQL in use)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.conversation import Source, Speaker
from app.gaf import db as gaf_db
from app.gaf import reader
from app.gaf.models import GafBase, GafPlaygroundCall, GafPlivoCall, GafVoiceCallLog, GafVoiceChat

ORG = 20
START = datetime(2026, 12, 7, 13, 29, 39, 529670)  # the recording_started event, GAF local time


def _at(seconds: float) -> datetime:
    return datetime.fromtimestamp(START.timestamp() + seconds)


@pytest.fixture
def gaf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """A GAF database with one playground call, plus the environment pointing voice-evals at it."""
    url = f"sqlite:///{tmp_path / 'gaf.db'}"
    storage = tmp_path / "gaf-storage"
    (storage / "app/private/20/voice_dumps").mkdir(parents=True)
    (storage / "app/private/20/voice_dumps/wsvoice_1.mkv").write_bytes(b"recording")
    for key, value in {"GAF_DB_URL": url, "GAF_ORG_ID": str(ORG), "GAF_STORAGE_DIR": str(storage)}.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    gaf_db._factory.cache_clear()

    seed = create_engine(url)  # the one writer: GAF itself, never voice-evals
    GafBase.metadata.create_all(seed)
    with Session(seed) as s:
        s.add_all([
            GafPlaygroundCall(
                call_id="wsvoice_1", org_id=ORG, channel="playground", customer_id="1", duration_seconds=35,
                recording_path="app/private/20/voice_dumps/wsvoice_1.mkv",
                started_at=datetime(2026, 12, 7, 7, 59, 39, tzinfo=UTC),
            ),
            GafPlaygroundCall(call_id="other_org", org_id=99, channel="playground", customer_id="2"),
            GafPlivoCall(
                call_id="plivo_1", org_id=ORG, direction="inbound", status="completed",
                customer_caller_id="+911", business_caller_id="+912", agf_recording_path="x.mkv",
            ),
            GafVoiceChat(
                org_id=ORG, call_id="wsvoice_1", role="bot", type="audio_call_transcript", created_at=_at(2),
                message='{"content": "Namaste sir"}',  # JSON encoded twice, as GAF sometimes stores it
            ),
            GafVoiceChat(
                org_id=ORG, call_id="wsvoice_1", role="system", type="text", created_at=_at(7),
                message={"content": "The customer has gone quiet."},
            ),
            GafVoiceChat(
                org_id=ORG, call_id="wsvoice_1", role="user", type="audio_call_transcript", created_at=_at(9),
                message={"content": "Haan boliye"},
            ),
            GafVoiceCallLog(
                call_id="wsvoice_1", org_id=ORG, event_type="recording_started", data={}, occurred_at=START,
            ),
            GafVoiceCallLog(
                call_id="wsvoice_1", org_id=ORG, event_type="provider_event_received", data={}, occurred_at=_at(1),
            ),
            GafVoiceCallLog(
                call_id="wsvoice_1", org_id=ORG, event_type="ttfa_latency", data={"latency_ms": 478},
                occurred_at=_at(1.3),
            ),
            GafVoiceCallLog(
                call_id="wsvoice_1", org_id=ORG, event_type="tool_call", correlation_id="call_1",
                data={"tool_name": "lookup_store", "arguments": {"city": "Pune"}, "tool_call_id": "call_1"},
                occurred_at=_at(10),
            ),
            GafVoiceCallLog(
                call_id="wsvoice_1", org_id=ORG, event_type="tool_result", correlation_id="call_1",
                data={"tool_name": "lookup_store", "duration_ms": 120, "tool_call_id": "call_1"},
                occurred_at=_at(10.12),
            ),
        ])
        s.commit()
    seed.dispose()
    with gaf_db.get_gaf_session_factory()() as session:
        yield session
    get_settings.cache_clear()
    gaf_db._factory.cache_clear()


def test_a_call_is_found_in_whichever_channel_table_holds_it(gaf: Session) -> None:
    assert reader.get_call(gaf, ORG, "wsvoice_1") is not None
    plivo = reader.get_call(gaf, ORG, "plivo_1")
    assert plivo is not None and plivo.channel == "plivo" and plivo.caller_id == "+911"


def test_another_organizations_call_is_not_visible(gaf: Session) -> None:
    assert reader.get_call(gaf, ORG, "other_org") is None
    assert {c.call_id for c in reader.list_calls(gaf, ORG)} == {"wsvoice_1", "plivo_1"}


def test_the_transcript_keeps_only_spoken_lines_and_reads_double_encoded_json(gaf: Session) -> None:
    lines = reader.transcript(gaf, ORG, "wsvoice_1")
    assert [(line.speaker, line.text) for line in lines] == [
        (Speaker.AGENT, "Namaste sir"), (Speaker.CUSTOMER, "Haan boliye"),
    ]


def test_events_drop_the_provider_noise(gaf: Session) -> None:
    kinds = [e.event_type for e in reader.events(gaf, ORG, "wsvoice_1")]
    assert kinds == ["recording_started", "ttfa_latency", "tool_call", "tool_result"]


def test_a_conversation_has_tool_calls_with_their_result_and_time_from_the_recording_start(gaf: Session) -> None:
    conversation = reader.to_conversation(gaf, ORG, "wsvoice_1")
    assert conversation is not None
    assert conversation.source is Source.PRODUCTION and conversation.tools_observed
    [tool] = conversation.tool_calls
    assert (tool.name, tool.arguments, tool.at) == ("lookup_store", {"city": "Pune"}, 10.0)
    assert tool.result == {"duration_ms": 120}
    assert [(t.index, t.speaker, t.start) for t in conversation.turns] == [
        (1, Speaker.AGENT, 2.0), (2, Speaker.CUSTOMER, 9.0),
    ]
    assert conversation.extra["ttfa_latency"] == [{"at": 1.3, "latency_ms": 478}]
    assert conversation.audio_path is not None and conversation.audio_path.endswith("wsvoice_1.mkv")


def test_a_call_with_no_log_does_not_claim_that_no_tools_were_used(gaf: Session) -> None:
    conversation = reader.to_conversation(gaf, ORG, "plivo_1")
    assert conversation is not None and not conversation.tools_observed and conversation.tool_calls == ()


def test_an_unknown_call_has_no_conversation(gaf: Session) -> None:
    assert reader.to_conversation(gaf, ORG, "nope") is None


def test_a_recording_outside_gafs_storage_is_not_served(gaf: Session, tmp_path: Path) -> None:
    (tmp_path / "secret.mkv").write_bytes(b"x")
    call = reader.get_call(gaf, ORG, "wsvoice_1")
    assert call is not None
    outside = reader.GafCall(**{**call.__dict__, "recording_path": "../secret.mkv"})
    assert reader.resolve_recording(call) is not None
    assert reader.resolve_recording(outside) is None


def test_the_connection_cannot_write(gaf: Session) -> None:
    with pytest.raises(OperationalError):
        gaf.execute(text("DELETE FROM playground_voice_calls"))


def test_without_a_gaf_database_there_is_nothing_to_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GAF_DB_URL", "")
    get_settings.cache_clear()
    with pytest.raises(gaf_db.GafNotConfigured):
        gaf_db.get_gaf_session_factory()
    get_settings.cache_clear()
