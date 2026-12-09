"""The demo runs on real providers: the Gemini judge, Deepgram speech-to-text and the live simulator.

Only the test-case generator stays a mock (it has no real provider yet). The real providers were already coded; what
changes is that they are the defaults, so a new checkout, a new organization's seeded judge rule and the sample ``.env``
all point at them. The offline tests need no keys. The live ones (RUN_LIVE=1) spend real Gemini and Deepgram money and
use a real recorded call from ``backend/real_calls/`` (gitignored); they are skipped when that file is missing.

Contract these tests set:
  * With no environment overrides, ``Settings`` gives ``default_judge_provider="google"``, ``asr_provider="deepgram"``,
    ``simulator_provider="gaf"`` and ``generator_provider="mock"``.
  * The seeded judge rule runs on the Gemini judge.
  * ``.env.example`` names the three API keys and the three provider settings.
  * A missing key fails with a message that names it; nothing falls back to a mock.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.asr.deepgram import AsrError
from app.config import Settings, get_settings
from app.conversation import Conversation, Source, Speaker
from app.judge.base import VoiceJudgeError
from app.services.rules import default_definition
from tests.conftest import add_call, add_rule

BACKEND = Path(__file__).resolve().parents[1]
API = "/api/v1/simulations"
EVALS = "/api/v1/voice-evals"
REAL_CALL = BACKEND / "real_calls" / "wsvoice_3a561a65b406" / "original.flac"

live = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="spends real money; set RUN_LIVE=1 to run")
needs_recording = pytest.mark.skipif(not REAL_CALL.exists(), reason="the real recording is not on this machine")


def env_value(name: str) -> str:
    for line in (BACKEND / ".env").read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == name and value.strip():
            return value.strip()
    pytest.fail(f"{name} is not set in backend/.env")


@pytest.fixture
def no_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings as a fresh checkout sees them: no provider chosen in the environment."""
    for name in ("DEFAULT_JUDGE_PROVIDER", "ASR_PROVIDER", "SIMULATOR_PROVIDER", "GENERATOR_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()


# ── 1. the defaults are the real providers ───────────────────────────────


def test_the_defaults_are_the_real_providers_except_the_generator(no_overrides: None) -> None:
    defaults = Settings(_env_file=None)  # type: ignore[call-arg]

    assert defaults.default_judge_provider == "google"
    assert defaults.asr_provider == "deepgram"
    assert defaults.simulator_provider == "gaf"
    assert defaults.generator_provider == "mock"


def test_a_new_organizations_seeded_judge_rule_runs_on_gemini(settings: Settings, no_overrides: None) -> None:
    agent: dict[str, Any] = default_definition()["agent"]  # type: ignore[assignment]

    assert agent.get("provider", "google") == "google"


def test_the_sample_env_names_the_keys_and_the_provider_settings() -> None:
    example = (BACKEND / ".env.example").read_text()

    for name in (
        "GEMINI_API_KEY", "OPENAI_API_KEY", "DEEPGRAM_API_KEY",
        "DEFAULT_JUDGE_PROVIDER", "ASR_PROVIDER", "SIMULATOR_PROVIDER",
    ):
        assert f"{name}=" in example, f"{name} is missing from .env.example"


# ── 2. a missing key says so; nothing falls back to a mock ───────────────


def test_the_gemini_judge_without_its_key_names_the_key(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.judge.gemini import gemini_judge

    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()

    with pytest.raises(VoiceJudgeError, match="GEMINI_API_KEY"):
        gemini_judge(file_path="x.wav", call_id="c1", prompt="judge this", model="gemini-3.6-flash")


def test_deepgram_without_its_key_names_the_key(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from app.asr.factory import transcribe

    monkeypatch.setenv("DEEPGRAM_API_KEY", "")
    get_settings.cache_clear()
    audio = tmp_path / "call.wav"
    audio.write_bytes(b"RIFF0000WAVEfmt ")

    with pytest.raises(AsrError, match="DEEPGRAM_API_KEY"):
        transcribe(Conversation(call_id="c1", source=Source.PRODUCTION, audio_path=str(audio)), "deepgram")


def test_deepgram_listens_for_english_mixed_with_other_languages_by_default(tmp_path: Path) -> None:
    """The calls here switch between Hindi and English; without a language Deepgram hears little of the Hindi."""
    from app.asr.deepgram import build_params

    audio = tmp_path / "call.flac"

    assert build_params(audio, "nova-3")["language"] == "multi"
    assert build_params(audio, "nova-3", "en")["language"] == "en"


# ── 3. a live run is judged by a real judge, never by the mock one ───────


def make_case(client: TestClient, key: str) -> int:
    response = client.post(f"{API}/scenarios", json={
        "key": key, "title": key.title(), "persona": "A shopper.", "goal": "Ask about shoes.",
        "user_script": ["Hello."], "character": "priya",
        "expected_tool_calls": [{"name": "search_products", "arguments": {}}],
    })
    assert response.status_code == 200, response.text
    return int(response.json()["id"])


def test_a_live_run_with_the_gemini_judge_is_accepted_and_the_mock_simulator_is_refused(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="google")
    case = make_case(client, "judged_live")
    monkeypatch.setenv("GAF_WS_URL", "ws://127.0.0.1:9/voice/ws")  # nobody home: the call errors, no model is paid
    monkeypatch.setenv("GAF_TOKEN", "a-token")

    monkeypatch.setenv("SIMULATOR_PROVIDER", "gaf")
    get_settings.cache_clear()
    accepted = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [case]})

    monkeypatch.setenv("SIMULATOR_PROVIDER", "mock")
    get_settings.cache_clear()
    refused = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [case]})

    assert accepted.status_code == 200, accepted.text
    assert refused.status_code == 422 and "mock simulator" in refused.text


# ── 4. live: a real recording, transcribed and judged for real ───────────


def real_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GEMINI_API_KEY", "DEEPGRAM_API_KEY"):
        monkeypatch.setenv(name, env_value(name))
    monkeypatch.setenv("DEFAULT_JUDGE_PROVIDER", "google")
    monkeypatch.setenv("ASR_PROVIDER", "deepgram")
    get_settings.cache_clear()


@live
@needs_recording
def test_deepgram_transcribes_a_real_call_into_both_speakers_with_timings(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.asr.factory import transcribe

    real_settings(monkeypatch)

    turns = transcribe(
        Conversation(call_id="real-1", source=Source.PRODUCTION, audio_path=str(REAL_CALL)), "deepgram"
    ).turns

    assert {t.speaker for t in turns} == {Speaker.CUSTOMER, Speaker.AGENT}
    assert all(t.text.strip() and t.end > t.start for t in turns)
    assert [t.start for t in turns] == sorted(t.start for t in turns)


@live
@needs_recording
def test_a_real_recording_is_judged_by_gemini_listed_in_the_history_and_promoted_with_strict_timing(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_settings(monkeypatch)
    add_rule(db, provider="google")
    # The recording sits in the real calls folder, which stands in for GAF's storage here.
    monkeypatch.setenv("GAF_STORAGE_DIR", str(REAL_CALL.parent.parent))
    get_settings.cache_clear()
    add_call(db, settings, "real-1", channel="playground", path=f"{REAL_CALL.parent.name}/{REAL_CALL.name}")

    started = client.post(f"{EVALS}/run", json={"call_ids": ["real-1"]})
    assert started.status_code == 200, started.text
    detail = client.get(f"{EVALS}/real-1").json()

    assert detail["transcript"], detail
    assert detail["judge_model"].startswith("gemini"), detail["judge_model"]
    assert detail["transcript_model"] and "mock" not in detail["transcript_model"]
    assert "real-1" in [c["call_id"] for c in client.get(f"{EVALS}/evals?per_page=50").json()["data"]]
    promoted = client.post(f"{EVALS}/calls/real-1/promote")
    assert promoted.status_code == 200, promoted.text
    scenario = promoted.json()["scenario"]
    assert scenario["replay_mode"] == "strict" and scenario["customer_turns"], promoted.json()
