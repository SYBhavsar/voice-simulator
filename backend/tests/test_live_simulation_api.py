"""A real simulated call: a Gemini Live caller phones GAF's voice agent over GAF's voice WebSocket, as a user.

Nothing here is faked. The ``gaf`` simulator opens a Gemini Live session whose instructions come from the case's
persona, goal and character, and dials GAF (``GAF_WS_URL`` with ``GAF_TOKEN``) on a fresh ``simulator_`` chat. GAF
keeps the call; the words, tool calls and recording are read back from GAF's database. Judging and metrics are out of
scope here.

These tests spend real Gemini and OpenAI money and need GAF running locally, plus a real ``GEMINI_API_KEY`` and
``GAF_TOKEN``, ``GAF_DB_URL``, ``GAF_ORG_ID`` and ``GAF_STORAGE_DIR`` in ``backend/.env``. They run only when
``RUN_LIVE=1``. The last two (unreachable GAF, missing key) fail before any model is called and always run.

Contract these tests set for the code:
  * ``SIMULATOR_PROVIDER=gaf`` selects the GAF simulator; ``LIVE_MAX_CALL_SECONDS`` caps one call.
  * A call detail has ``end_reason``: ``goal_reached`` | ``max_length``.
  * A call that could not be played still appears in the run detail's ``calls`` as an errored call whose error names
    what was wrong.
"""

from __future__ import annotations

import array
import os
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import av
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.gaf import db as gaf_db
from tests.conftest import add_rule

API = "/api/v1/simulations"
GAF_HTTP = "http://localhost:8000"
DEMO_ENV = Path(__file__).resolve().parents[1] / ".env"

live = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="spends real money; set RUN_LIVE=1 to run")

SHOES_GOAL = (
    "Find out whether the Men's Running Shoes are in stock. Ask the agent about them, listen to the answer, "
    "then thank the agent and hang up."
)
LONG_GOAL = (
    "Ask the agent about every product it sells, one at a time: headphones, speakers, running shoes, sneakers, "
    "yoga mats, and anything else you can think of. Never hang up; keep asking about the next product."
)


# ── helpers ──────────────────────────────────────────────────────────────


def demo_env(name: str) -> str:
    """A value the demo itself runs with, read from backend/.env (the test settings replace them with dummies)."""
    for line in DEMO_ENV.read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == name and value.strip():
            return value.strip()
    pytest.fail(f"{name} is not set in backend/.env; the live tests need it")


def real_gemini_key() -> str:
    return demo_env("GEMINI_API_KEY")


def gaf_is_up() -> bool:
    try:
        with urllib.request.urlopen(f"{GAF_HTTP}/docs", timeout=3) as response:
            return bool(response.status == 200)
    except (urllib.error.URLError, OSError):
        return False


@pytest.fixture
def live_settings(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Settings for a real call: the GAF simulator, the real keys, the real GAF."""
    if not gaf_is_up():
        pytest.fail(f"GAF is not running at {GAF_HTTP}; start it before running live tests")
    monkeypatch.setenv("SIMULATOR_PROVIDER", "gaf")
    monkeypatch.setenv("GEMINI_API_KEY", real_gemini_key())
    for name in ("GAF_TOKEN", "GAF_DB_URL", "GAF_ORG_ID", "GAF_STORAGE_DIR"):
        monkeypatch.setenv(name, demo_env(name))
    monkeypatch.setenv("LIVE_MAX_CALL_SECONDS", "150")  # the agent is slow and wordy: calls take 60 to 120 s
    get_settings.cache_clear()
    gaf_db._factory.cache_clear()
    yield get_settings()
    get_settings.cache_clear()
    gaf_db._factory.cache_clear()


def make_case(client: TestClient, key: str, goal: str, character: str = "priya") -> int:
    response = client.post(f"{API}/scenarios", json={
        "key": key, "title": key.title(), "persona": "A shopper phoning an online store.", "goal": goal,
        "user_script": ["Hello, I have a question about a product."], "character": character,
        # A case must name a tool call to be saved; the live caller ignores it and the agent's tools are its own.
        "expected_tool_calls": [{"name": "search_products", "arguments": {}}],
    })
    assert response.status_code == 200, response.text
    return int(response.json()["id"])


def play(client: TestClient, scenario_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run one simulated call; returns the run detail and the call's detail (empty when the call stored nothing)."""
    started = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [scenario_id]})
    assert started.status_code == 200, started.text
    run_id = started.json()["run_id"]
    run: dict[str, Any] = client.get(f"{API}/runs/{run_id}").json()
    assert len(run["calls"]) == 1, run
    detail = client.get(f"{API}/calls/{run['calls'][0]['call_id']}")
    return run, detail.json() if detail.status_code == 200 else {}


def spoken(detail: dict[str, Any], speaker: str) -> str:
    return " ".join(t["text"] for t in detail["turns"] if t["speaker"] == speaker).lower()


def caller_pauses(detail: dict[str, Any]) -> list[float]:
    """How long the caller waited after the agent stopped before each of their turns."""
    turns = detail["turns"]
    return [
        round(turns[i]["start"] - turns[i - 1]["end"], 2)
        for i in range(1, len(turns))
        if turns[i]["speaker"] == "customer" and turns[i - 1]["speaker"] == "agent"
    ]


def channel_levels(client: TestClient, call_id: str, tmp_path: Path) -> tuple[int, list[int]]:
    """Channel count and the peak level (0 to 32767) of each channel of a stored recording."""
    response = client.get(f"{API}/audio/{call_id}")
    assert response.status_code == 200, response.text
    target = tmp_path / "recording.bin"
    target.write_bytes(response.content)
    peaks: list[int] = []
    with av.open(str(target)) as container:
        stream = container.streams.audio[0]
        channels = stream.channels
        resampler = av.AudioResampler(format="s16", layout="stereo" if channels >= 2 else "mono", rate=24000)
        samples = array.array("h")
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                samples.frombytes(bytes(out.planes[0])[: out.samples * channels * 2])
    for ch in range(channels):
        peaks.append(max((abs(s) for s in samples[ch::channels]), default=0))
    return channels, peaks


# ── 1. a call is stored with both sides ──────────────────────────────────


@live
def test_a_run_stores_a_call_with_both_sides_in_the_run(
    client: TestClient, db: Session, live_settings: Settings
) -> None:
    add_rule(db)
    case = make_case(client, "shoes_dev", SHOES_GOAL, character="dev")

    run, detail = play(client, case)

    assert run["calls"][0]["error"] is None, run["calls"][0]
    assert detail["status"] != "errored"
    assert detail["character"] == "dev"
    speakers = {t["speaker"] for t in detail["turns"]}
    assert speakers == {"agent", "customer"}
    assert all(t["text"].strip() and t["end"] > t["start"] for t in detail["turns"])
    runs = client.get(f"{API}/runs").json()["runs"]
    assert [r["total_calls"] for r in runs] == [1], "the run lists its call"
    assert client.get(f"{API}/runs/{run['id']}").json()["calls"][0]["call_id"] == detail["call_id"]


# ── 2. the stored audio is real speech from both sides ───────────────────


@live
def test_the_stored_recording_is_stereo_with_speech_from_both_sides(
    client: TestClient, db: Session, live_settings: Settings, tmp_path: Path
) -> None:
    add_rule(db)
    case = make_case(client, "shoes_audio", SHOES_GOAL)

    _, detail = play(client, case)

    assert detail["has_recording"] is True
    assert detail["duration_seconds"] and detail["duration_seconds"] > 3
    channels, peaks = channel_levels(client, detail["call_id"], tmp_path)
    assert channels == 2, "caller on one channel, agent on the other"
    assert all(peak > 1000 for peak in peaks), f"a silent channel: {peaks}"


# ── 3. the caller pursues the goal ───────────────────────────────────────


@live
def test_the_caller_asks_the_agent_about_the_goal_and_the_agent_looks_it_up(
    client: TestClient, db: Session, live_settings: Settings
) -> None:
    add_rule(db)
    case = make_case(client, "shoes_goal", SHOES_GOAL)

    _, detail = play(client, case)

    assert "shoe" in spoken(detail, "customer"), spoken(detail, "customer")
    names = [call["name"] for call in detail["tool_calls"]]
    assert any(name in {"search_products", "get_product_details", "check_stock"} for name in names), names


# ── 4. the character changes the caller's behaviour ──────────────────────


@live
def test_a_slow_character_waits_before_every_reply(
    client: TestClient, db: Session, live_settings: Settings
) -> None:
    """Dev waits 1.8 s after the agent finishes (see app/simulation/characters.py); allow a little timing slack."""
    add_rule(db)
    case = make_case(client, "shoes_slow", SHOES_GOAL, character="dev")

    _, detail = play(client, case)

    pauses = caller_pauses(detail)
    assert pauses, detail["turns"]
    assert all(pause >= 1.6 for pause in pauses), pauses


# ── 5. hanging up ends the call as goal reached ──────────────────────────


@live
def test_the_caller_hanging_up_ends_the_call_as_goal_reached(
    client: TestClient, db: Session, live_settings: Settings
) -> None:
    add_rule(db)
    case = make_case(client, "shoes_hangup", SHOES_GOAL)

    run, detail = play(client, case)

    assert run["calls"][0]["error"] is None
    assert detail["end_reason"] == "goal_reached"
    assert detail["duration_seconds"] < 150


# ── 6. a call past the cap ends as max length ────────────────────────────


@live
def test_a_call_that_runs_past_the_cap_ends_as_max_length(
    client: TestClient, db: Session, live_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIVE_MAX_CALL_SECONDS", "15")
    get_settings.cache_clear()
    add_rule(db)
    case = make_case(client, "never_hangs_up", LONG_GOAL)

    started = time.monotonic()
    run, detail = play(client, case)
    elapsed = time.monotonic() - started

    assert run["calls"][0]["error"] is None
    assert detail["end_reason"] == "max_length"
    assert 12 <= detail["duration_seconds"] <= 25
    assert elapsed < 60, "the run must stop at the cap, not hang"


# ── 7. a call that cannot be played says why (no model is called) ────────


def test_an_unreachable_agent_fails_the_call_with_a_clear_error(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIMULATOR_PROVIDER", "gaf")
    monkeypatch.setenv("GAF_WS_URL", "ws://127.0.0.1:9/voice/ws")  # nothing listens on the discard port
    monkeypatch.setenv("GAF_TOKEN", "a-token")
    get_settings.cache_clear()
    add_rule(db)
    case = make_case(client, "nobody_home", SHOES_GOAL)

    started = time.monotonic()
    run, _ = play(client, case)

    row = run["calls"][0]
    assert row["status"] == "errored"
    assert "ws://127.0.0.1:9/voice/ws" in row["error"] and "a-token" not in row["error"], row["error"]
    assert time.monotonic() - started < 30
    get_settings.cache_clear()


def test_a_missing_gemini_key_fails_the_call_naming_the_key(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIMULATOR_PROVIDER", "gaf")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GAF_TOKEN", "a-token")
    get_settings.cache_clear()
    add_rule(db)
    case = make_case(client, "no_key", SHOES_GOAL)

    run, _ = play(client, case)

    row = run["calls"][0]
    assert row["status"] == "errored"
    assert "GEMINI_API_KEY" in row["error"], row["error"]
    get_settings.cache_clear()
