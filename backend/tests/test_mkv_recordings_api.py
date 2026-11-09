"""Recordings stored as Matroska (.mkv) with FLAC audio: the format real call dumps come in.

The judges and the speech-to-text take FLAC (OpenAI takes only wav or mp3) but not the Matroska container, and a
browser cannot play it, so everything that reads audio gets an unwrapped copy: a cached FLAC under
``storage/converted/`` (a WAV for OpenAI). The original file is never touched. Formats the app already handled are
used exactly as before, and a file that cannot be read errors only its own call.
"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from typing import Any

import av
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.asr import factory as asr_factory
from app.config import Settings
from app.conversation import Turn
from app.models import PlivoVoiceCall
from tests.conftest import ORG, add_call, add_rule
from tests.test_voice_evals_api import poll, verdict

RECORDING = "/api/v1/voice-evals/recordings/{call_id}"
RUN_NOW = "/api/v1/voice-evals/run-now"
JUDGED = ("passed", "failed")  # a call the judge gave a verdict on, as opposed to one that errored


# ── helpers ──────────────────────────────────────────────────────────────


def make_mkv(path: Path, seconds: float = 0.3) -> None:
    """A real Matroska file holding mono 24 kHz FLAC audio (silence)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = int(24000 * seconds)
    with av.open(str(path), "w", format="matroska") as out:
        stream = out.add_stream("flac", rate=24000, layout="mono")
        frame = av.AudioFrame(format="s16", layout="mono", samples=samples)
        frame.planes[0].update(bytes(samples * 2))
        frame.sample_rate = 24000
        frame.pts = 0
        for packet in stream.encode(frame):
            out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)


def add_mkv_call(db: Session, settings: Settings, call_id: str, content: bytes | None = None) -> Path:
    """A call whose recording is an .mkv in storage; ``content`` replaces the audio with arbitrary bytes."""
    relative = f"app/private/20/voice_dumps/{call_id}.mkv"
    target = settings.storage_dir / relative
    if content is None:
        make_mkv(target)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    db.add(PlivoVoiceCall(
        call_id=call_id, org_id=ORG, customer_caller_id="+911", business_caller_id="+912",
        status="completed", agf_recording_path=relative,
    ))
    db.commit()
    return target


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def result_for(run: dict[str, Any], call_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(r for r in run["results"] if r["call_id"] == call_id)
    return found


class CapturingGemini:
    """Stands in for ``google.genai.Client``: keeps the audio part it was sent and answers with a verdict."""

    def __init__(self) -> None:
        self.parts: list[Any] = []
        self.models = self

    def generate_content(self, **kwargs: Any) -> Any:
        self.parts.extend(kwargs["contents"])
        return type("Response", (), {"text": verdict(True)})()


class CapturingOpenAI:
    """Stands in for ``openai.OpenAI``: keeps the request messages and answers with a verdict."""

    def __init__(self) -> None:
        self.messages: list[Any] = []
        self.chat = self
        self.completions = self

    def create(self, **kwargs: Any) -> Any:
        self.messages.extend(kwargs["messages"])
        message = type("Message", (), {"content": verdict(True)})()
        return type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()


def hear_with(monkeypatch: pytest.MonkeyPatch, seen: list[str]) -> None:
    """A speech-to-text that records the file it was given."""
    def asr(*, file_path: str, call_id: str) -> tuple[Turn, ...]:
        seen.append(file_path)
        return ()

    monkeypatch.setitem(asr_factory._PROVIDERS, "mock", asr)


# ── playback ─────────────────────────────────────────────────────────────


def test_an_mkv_recording_plays_back_as_flac(client: TestClient, db: Session, settings: Settings) -> None:
    add_mkv_call(db, settings, "mkv-1")

    response = client.get(RECORDING.format(call_id="mkv-1"))

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/flac"
    assert response.content[:4] == b"fLaC"


def test_the_conversion_is_cached_and_the_original_is_never_touched(
    client: TestClient, db: Session, settings: Settings
) -> None:
    original = add_mkv_call(db, settings, "mkv-1")
    before = sha(original)

    client.get(RECORDING.format(call_id="mkv-1"))
    copies = list((settings.storage_dir / "converted").glob("*"))
    stamp = copies[0].stat().st_mtime_ns
    client.get(RECORDING.format(call_id="mkv-1"))

    assert len(copies) == 1 and copies[0].suffix == ".flac"
    assert [p.stat().st_mtime_ns for p in (settings.storage_dir / "converted").glob("*")] == [stamp]
    assert sha(original) == before


def test_a_wav_recording_is_served_exactly_as_before(client: TestClient, db: Session, settings: Settings) -> None:
    add_call(db, settings, "wav-1")

    response = client.get(RECORDING.format(call_id="wav-1"))

    assert response.status_code == 200
    assert response.content == (settings.storage_dir / "wav-1.wav").read_bytes()
    assert not (settings.storage_dir / "converted").exists()


def test_a_file_that_is_not_audio_cannot_be_played(client: TestClient, db: Session, settings: Settings) -> None:
    add_mkv_call(db, settings, "bad-1", content=b"this is not matroska")

    response = client.get(RECORDING.format(call_id="bad-1"))

    assert response.status_code == 422
    assert "could not read audio" in response.json()["detail"]


# ── judging ──────────────────────────────────────────────────────────────


def test_the_judge_is_given_flac_for_an_mkv_call(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = CapturingGemini()
    monkeypatch.setattr("app.judge.gemini._client", lambda _key: fake)
    add_rule(db, provider="google")
    add_mkv_call(db, settings, "mkv-1")

    run = poll(client, client.post(RUN_NOW).json()["run_id"])

    assert result_for(run, "mkv-1")["status"] in JUDGED
    assert fake.parts[0].inline_data.mime_type == "audio/flac"
    assert fake.parts[0].inline_data.data[:4] == b"fLaC"


def test_openai_is_given_a_wav_for_an_mkv_call(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = CapturingOpenAI()
    monkeypatch.setattr("app.judge.openai._client", lambda _key: fake)
    add_rule(db, provider="openai")
    add_mkv_call(db, settings, "mkv-1")

    run = poll(client, client.post(RUN_NOW).json()["run_id"])

    sent = fake.messages[1]["content"][0]["input_audio"]
    assert result_for(run, "mkv-1")["status"] in JUDGED
    assert sent["format"] == "wav"
    assert base64.b64decode(sent["data"])[:4] == b"RIFF"


def test_the_speech_to_text_is_given_the_flac_copy(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    hear_with(monkeypatch, seen)
    add_rule(db, provider="mock")
    add_mkv_call(db, settings, "mkv-1")

    poll(client, client.post(RUN_NOW).json()["run_id"])

    assert len(seen) == 1 and seen[0].endswith(".flac") and "converted" in seen[0]


def test_formats_that_were_already_supported_are_not_converted(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    hear_with(monkeypatch, seen)
    add_rule(db, provider="mock")
    add_call(db, settings, "wav-1")

    poll(client, client.post(RUN_NOW).json()["run_id"])

    assert seen == [str(settings.storage_dir / "wav-1.wav")]
    assert not (settings.storage_dir / "converted").exists()


def test_an_unreadable_recording_errors_only_its_own_call(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_rule(db, provider="mock")
    add_mkv_call(db, settings, "bad-1", content=b"this is not matroska")
    add_mkv_call(db, settings, "good-1")

    run = poll(client, client.post(RUN_NOW).json()["run_id"])

    assert result_for(run, "good-1")["status"] in JUDGED
    bad = result_for(run, "bad-1")
    assert bad["status"] == "errored" and "could not read audio" in bad["error"]


def test_the_size_limit_applies_to_the_file_that_is_actually_sent(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    original = add_mkv_call(db, settings, "mkv-1")
    converted = len(client.get(RECORDING.format(call_id="mkv-1")).content)
    assert original.stat().st_size < converted  # the unwrapped copy is the bigger one in this tiny fixture
    monkeypatch.setattr(settings, "max_recording_mb", (original.stat().st_size + converted) / 2 / (1024 * 1024))

    run = poll(client, client.post(RUN_NOW).json()["run_id"])

    failed = result_for(run, "mkv-1")
    assert failed["status"] == "errored" and "MB limit" in failed["error"]
