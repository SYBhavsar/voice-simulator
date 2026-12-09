"""The GAF simulator against a local WebSocket server that speaks GAF's voice protocol.

GAF's socket sends one JSON ``connected`` frame, then PCM audio only; the words and tool calls are in GAF's database
once it has closed the call. The test server plays GAF: it greets, listens until ``end_call`` and then writes the
call, its transcript, its events and its recording into the GAF test database, as GAF itself would. The customer is
the original recorded clips (a replay), so no Gemini key is involved. A real GAF end-to-end check is manual.
"""

from __future__ import annotations

import asyncio
import json
import math
import struct
import threading
import wave
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from websockets.asyncio.server import ServerConnection, serve

from app.config import Settings, get_settings
from app.conversation import Source, Speaker, Turn
from app.gaf import db as gaf_db
from app.gaf.models import GafPlaygroundCall, GafVoiceCallLog, GafVoiceChat
from app.models import SimulatedCall, SimulationScenario
from app.simulation.base import Scenario, SimulationError
from app.simulation.gaf import CHANNEL_PREFIX, _with_measured_times, gaf_simulator
from tests import test_live_replay
from tests.conftest import GAF_ORG, ORG, add_rule
from tests.test_live_replay import RATE, ramp, strict_scenario, turns_for, write_clip

clips_folder = test_live_replay.clips_folder  # the fixture, shared

API = "/api/v1/simulations"
CALL_ID = "wsvoice_simtest1"
TOKEN = "user-token-123"
START = datetime(2026, 12, 9, 10, 0, 0)  # GAF's local clock, as the log stores it


def tone(seconds: float) -> bytes:
    return b"".join(
        struct.pack("<h", int(6000 * math.sin(2 * math.pi * 300 * n / RATE))) for n in range(int(seconds * RATE))
    )


class FakeGaf:
    """GAF's voice endpoint: what it sends on the socket, and what it leaves in its database afterwards."""

    def __init__(self, settings: Settings, *, send_connected: bool = True, finalise: bool = True) -> None:
        self.settings = settings
        self.send_connected = send_connected
        self.finalise = finalise
        self.requests: list[dict[str, list[str]]] = []
        self.received_audio = 0
        self.port = 0
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._stop: asyncio.Future[None] | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/api/v1/chat-playground/voice/ws"

    def start(self) -> None:
        self._thread.start()
        assert self._ready.wait(5)

    def stop(self) -> None:
        self._loop.call_soon_threadsafe(lambda: self._stop and self._stop.set_result(None))
        self._thread.join(5)

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._serve())

    async def _serve(self) -> None:
        self._stop = self._loop.create_future()
        async with serve(self._handle, "127.0.0.1", 0, max_size=None) as server:
            self.port = server.sockets[0].getsockname()[1]
            self._ready.set()
            await self._stop

    async def _handle(self, ws: ServerConnection) -> None:
        self.requests.append(parse_qs(urlparse(ws.request.path).query))
        if self.send_connected:
            await ws.send(json.dumps({"type": "connected", "call_id": CALL_ID, "channel_id": "x"}))
        greeting = tone(1.0)
        frame = RATE // 50 * 2
        for i in range(0, len(greeting), frame):  # the agent's greeting, paced like real speech
            await ws.send(greeting[i : i + frame])
            await asyncio.sleep(0.02)
        try:
            async for message in ws:
                if isinstance(message, bytes):
                    self.received_audio += len(message)
                elif json.loads(message).get("type") == "end_call":
                    break
        finally:
            if self.finalise:
                self._leave_the_record()

    def _leave_the_record(self) -> None:
        """What GAF writes once the call is over."""
        recording = f"app/private/20/voice_dumps/{CALL_ID}.wav"
        target = self.settings.gaf_storage_dir / recording
        target.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(target), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(tone(0.2))
        engine = create_engine(self.settings.gaf_db_url)
        with Session(engine) as gaf:
            gaf.add_all([
                GafPlaygroundCall(
                    call_id=CALL_ID, org_id=GAF_ORG, channel="playground", customer_id="1", recording_path=recording,
                    started_at=datetime.now(UTC) - timedelta(seconds=6), ended_at=datetime.now(UTC),
                    duration_seconds=6,
                ),
                GafVoiceCallLog(
                    call_id=CALL_ID, org_id=GAF_ORG, event_type="recording_started", data={}, occurred_at=START,
                ),
                GafVoiceCallLog(
                    call_id=CALL_ID, org_id=GAF_ORG, event_type="tool_call", correlation_id="c1",
                    data={"tool_name": "lookup_order", "arguments": {"id": 7}, "tool_call_id": "c1"},
                    occurred_at=START + timedelta(seconds=4),
                ),
                GafVoiceCallLog(
                    call_id=CALL_ID, org_id=GAF_ORG, event_type="tool_result", correlation_id="c1",
                    data={"tool_name": "lookup_order", "duration_ms": 90, "tool_call_id": "c1"},
                    occurred_at=START + timedelta(seconds=4.1),
                ),
                GafVoiceChat(
                    org_id=GAF_ORG, call_id=CALL_ID, role="bot", type="audio_call_transcript",
                    message={"content": "Hello, how can I help?"}, created_at=START + timedelta(seconds=1),
                ),
                GafVoiceChat(
                    org_id=GAF_ORG, call_id=CALL_ID, role="user", type="audio_call_transcript",
                    message={"content": "customer line 1"}, created_at=START + timedelta(seconds=3),
                ),
            ])
            gaf.commit()
        engine.dispose()


@pytest.fixture
def gaf_server(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGaf]:
    server = FakeGaf(settings)
    server.start()
    for key, value in {
        "GAF_WS_URL": server.url, "GAF_TOKEN": TOKEN, "GAF_FINALIZE_SECONDS": "5",
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    gaf_db._factory.cache_clear()
    yield server
    server.stop()


def replay_case(clips_folder: Path) -> Scenario:
    name = write_clip(clips_folder, "call-1/turn-02-customer.wav", ramp(RATE))
    return strict_scenario(turns_for([name], [2.0]))


def test_the_call_is_placed_as_the_user_on_a_fresh_simulator_chat(gaf_server: FakeGaf, clips_folder: Path) -> None:
    gaf_simulator(scenario=replay_case(clips_folder), scenario_id="1", agent_version="build-a", trial=1)

    [request] = gaf_server.requests
    assert request["token"] == [TOKEN]
    [channel] = request["channel_id"]
    assert channel.startswith(CHANNEL_PREFIX + "replay_")
    assert gaf_server.received_audio > 0  # the original customer's voice went down the line


def test_what_gaf_recorded_is_what_comes_back(gaf_server: FakeGaf, clips_folder: Path) -> None:
    output = gaf_simulator(scenario=replay_case(clips_folder), scenario_id="1", agent_version="build-a", trial=1)

    conversation = output.conversation
    assert conversation.source is Source.SIMULATED and conversation.tools_observed
    assert [(t.speaker, t.text) for t in conversation.turns] == [
        (Speaker.AGENT, "Hello, how can I help?"), (Speaker.CUSTOMER, "customer line 1"),
    ]
    [tool] = conversation.tool_calls
    assert (tool.name, tool.arguments, tool.result) == ("lookup_order", {"id": 7}, {"duration_ms": 90})
    assert conversation.extra["gaf_call_id"] == CALL_ID and conversation.extra["end_reason"] == "replay_finished"
    # the recording is GAF's own file, read where it is
    assert output.recorded_by_gaf and output.audio_file is not None and output.audio_file.name == f"{CALL_ID}.wav"
    assert output.audio_file.is_file()


def test_the_turns_are_timed_by_what_was_heard_when_the_counts_match(gaf_server: FakeGaf, clips_folder: Path) -> None:
    output = gaf_simulator(scenario=replay_case(clips_folder), scenario_id="1", agent_version="build-a", trial=1)

    agent, customer = output.conversation.turns
    assert agent.start < 0.5 and 0.9 < agent.end < 1.6  # the one-second greeting, as it played
    assert customer.start >= agent.end  # the clip came after the greeting, not at GAF's whole-second stamp


def test_a_missing_token_stops_before_dialling(
    gaf_server: FakeGaf, clips_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GAF_TOKEN", "")
    get_settings.cache_clear()

    with pytest.raises(SimulationError, match="GAF_TOKEN"):
        gaf_simulator(scenario=replay_case(clips_folder), scenario_id="1", agent_version="b", trial=1)
    assert gaf_server.requests == []


def test_a_gaf_that_never_names_the_call_is_an_error_without_the_token(
    gaf_server: FakeGaf, clips_folder: Path
) -> None:
    gaf_server.send_connected = False

    with pytest.raises(SimulationError) as caught:
        gaf_simulator(scenario=replay_case(clips_folder), scenario_id="1", agent_version="b", trial=1)

    assert TOKEN not in str(caught.value)


def test_a_call_gaf_never_finalises_times_out(
    gaf_server: FakeGaf, clips_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gaf_server.finalise = False
    monkeypatch.setenv("GAF_FINALIZE_SECONDS", "1")
    get_settings.cache_clear()

    with pytest.raises(SimulationError, match="did not finish saving"):
        gaf_simulator(scenario=replay_case(clips_folder), scenario_id="1", agent_version="b", trial=1)


def test_a_gaf_that_cannot_be_reached_is_an_error_that_hides_the_token(
    settings: Settings, clips_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GAF_WS_URL", "ws://127.0.0.1:1/voice/ws")
    monkeypatch.setenv("GAF_TOKEN", TOKEN)
    get_settings.cache_clear()

    with pytest.raises(SimulationError, match="cannot reach") as caught:
        gaf_simulator(scenario=replay_case(clips_folder), scenario_id="1", agent_version="b", trial=1)

    assert TOKEN not in str(caught.value)


# ── laying heard times over GAF's lines ─────────────────────────────────


def lines() -> tuple[Turn, ...]:
    return (
        Turn(1, Speaker.AGENT, "hello", 1.0, 1.0),
        Turn(2, Speaker.CUSTOMER, "hi", 3.0, 3.0),
        Turn(3, Speaker.AGENT, "bye", 5.0, 5.0),
    )


def test_heard_times_replace_gafs_when_each_side_matches_line_for_line() -> None:
    timed = _with_measured_times(lines(), [(0.1, 1.4), (5.2, 5.9)], [(2.5, 3.1)])

    assert [(t.index, t.speaker, t.start, t.end) for t in timed] == [
        (1, Speaker.AGENT, 0.1, 1.4), (2, Speaker.CUSTOMER, 2.5, 3.1), (3, Speaker.AGENT, 5.2, 5.9),
    ]


def test_gafs_times_are_kept_for_a_side_whose_counts_differ() -> None:
    timed = _with_measured_times(lines(), [(0.1, 1.4)], [(2.5, 3.1)])  # one agent stretch for two agent lines

    assert [(t.speaker, t.start) for t in timed] == [
        (Speaker.AGENT, 1.0), (Speaker.CUSTOMER, 2.5), (Speaker.AGENT, 5.0),
    ]


# ── through a run ───────────────────────────────────────────────────────


def test_a_run_judges_gafs_own_recording_and_leaves_the_file_where_gaf_keeps_it(
    client: TestClient, db: Session, settings: Settings, gaf_server: FakeGaf, clips_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SIMULATOR_PROVIDER", "gaf")
    get_settings.cache_clear()
    add_rule(db)
    name = write_clip(clips_folder, "call-1/turn-02-customer.wav", ramp(RATE))
    row = SimulationScenario(
        organization_id=ORG, key="replay", title="Replay", persona="The caller from a real call.", goal="Replay it.",
        user_script=["customer line 1"], expected_tool_calls=[], forbidden_tool_calls=[], mocked_tools=[],
        adversarial=False, character="orig", replay_mode="strict", customer_turns=turns_for([name], [2.0]),
        origin_findings=[], created_at=datetime.now(UTC),
    )
    db.add(row)
    db.commit()

    started = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [row.id]})
    assert started.status_code == 200, started.text
    run = client.get(f"{API}/runs/{started.json()['run_id']}").json()

    [call] = run["calls"]
    detail = client.get(f"{API}/calls/{call['call_id']}").json()
    assert call["status"] != "errored", run
    assert [t["text"] for t in detail["turns"]] == ["Hello, how can I help?", "customer line 1"]
    assert [c["name"] for c in detail["tool_calls"]] == ["lookup_order"]
    audio = client.get(f"{API}/audio/{call['call_id']}")
    assert audio.status_code == 200 and audio.content[:4] == b"RIFF"
    assert (settings.gaf_storage_dir / f"app/private/20/voice_dumps/{CALL_ID}.wav").is_file()  # not moved
    assert detail["has_recording"]
    agent, customer = detail["turns"]
    assert agent["end"] < customer["start"] and customer["start"] != 3.0  # heard times, not GAF's whole-second stamp

    # voice-evals keeps no copy of the call: its id in GAF, and what this run measured
    db.expire_all()
    stored = db.scalars(select(SimulatedCall)).one()
    assert stored.gaf_call_id == CALL_ID and stored.recording_path is None
    assert stored.conversation["turns"] == [] and stored.conversation["tool_calls"] == []
    assert stored.conversation["end_reason"] == "replay_finished"


def test_a_gaf_call_that_can_no_longer_be_read_still_shows_the_rest_of_the_call(
    client: TestClient, db: Session, settings: Settings, gaf_server: FakeGaf, clips_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SIMULATOR_PROVIDER", "gaf")
    get_settings.cache_clear()
    add_rule(db)
    name = write_clip(clips_folder, "call-1/turn-02-customer.wav", ramp(RATE))
    row = SimulationScenario(
        organization_id=ORG, key="replay", title="Replay", persona="p", goal="g", user_script=["customer line 1"],
        expected_tool_calls=[], forbidden_tool_calls=[], mocked_tools=[], adversarial=False, character="orig",
        replay_mode="strict", customer_turns=turns_for([name], [2.0]), origin_findings=[],
        created_at=datetime.now(UTC),
    )
    db.add(row)
    db.commit()
    started = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [row.id]})
    call_id = client.get(f"{API}/runs/{started.json()['run_id']}").json()["calls"][0]["call_id"]

    monkeypatch.setenv("GAF_DB_URL", "sqlite:////nonexistent/dir/gaf.db")  # GAF is gone
    get_settings.cache_clear()
    gaf_db._factory.cache_clear()
    detail = client.get(f"{API}/calls/{call_id}")

    assert detail.status_code == 200
    assert detail.json()["turns"] == [] and detail.json()["has_recording"] is False
    assert detail.json()["scenario_key"] == "replay"
