"""Real call recordings kept in a folder, replayed as simulated calls.

``real_calls/<call id>/`` holds a call's original recording, one audio clip per turn and a ``call.json`` (turns with
who spoke, when and what, the real tool calls, which clips look doubtful). Importing the folder adds each call to
the Calls list and makes a strict replay case from it, with the customer's real timing and clips. A replayed call's
audio is the customer's real clips at their original times, with a placeholder tone where the agent speaks.
"""

from __future__ import annotations

import array
import json
import math
import struct
import wave
from pathlib import Path
from typing import Any

import av
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from tests.conftest import add_rule
from tests.test_mkv_recordings_api import make_mkv

IMPORT = "/api/v1/simulations/real-calls/import"
SIM = "/api/v1/simulations"
CALLS = "/api/v1/voice-evals"
RATE = 24000

# (speaker, start, end, suspect): the second customer clip is one the preparation flagged as doubtful. The first
# customer turn starts after the mock agent's greeting (3.85 s) is over, so the two do not overlap in the audio.
TURNS = [
    ("agent", 0.2, 1.0, False),
    ("customer", 4.2, 5.2, False),
    ("agent", 5.8, 6.4, False),
    ("customer", 7.5, 8.1, True),
]


# ── helpers ──────────────────────────────────────────────────────────────


def write_sine(path: Path, seconds: float, amp: int = 8000, freq: int = 1000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = int(RATE * seconds)
    data = struct.pack(f"<{count}h", *(int(amp * math.sin(2 * math.pi * freq * n / RATE)) for n in range(count)))
    with av.open(str(path), "w", format="flac") as out:
        stream = out.add_stream("flac", rate=RATE, layout="mono")
        for i in range(0, count, 4096):
            size = min(4096, count - i)
            frame = av.AudioFrame(format="s16", layout="mono", samples=size)
            frame.planes[0].update(data[i * 2 : (i + size) * 2])
            frame.sample_rate = RATE
            frame.pts = i
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)


def make_call(
    root: Path, call_id: str, *, channel: str = "plivo", original: str = "original.flac",
    tools: list[dict[str, Any]] | None = None, turns: list[tuple[str, float, float, bool]] = TURNS,
) -> Path:
    folder = root / call_id
    folder.mkdir(parents=True)
    if original.endswith(".mkv"):
        make_mkv(folder / original, seconds=9)
    else:
        write_sine(folder / original, 9, amp=0)
    listed = []
    for number, (speaker, start, end, suspect) in enumerate(turns, 1):
        name = f"turn-{number:02d}-{speaker}.flac"
        write_sine(folder / name, end - start, freq=1000 if speaker == "customer" else 400)
        listed.append({
            "index": number, "speaker": speaker, "start": start, "end": end, "file": name,
            "text": f"{speaker} line {number}", "suspect": suspect,
        })
    (folder / "call.json").write_text(json.dumps({
        "call_id": call_id, "channel": channel, "recorded_on": "2026-11-04 17:26", "original_file": original,
        "duration_seconds": 9.0, "sample_rate": RATE, "turns": listed, "tool_calls": tools or [],
        "interrupt_offsets": [],
    }))
    return folder


@pytest.fixture
def real_calls(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "real_calls"
    root.mkdir()
    monkeypatch.setattr(settings, "real_calls_dir", root)
    return root


def imported(client: TestClient) -> dict[str, Any]:
    response = client.post(IMPORT)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def case_of(client: TestClient, call_id: str) -> dict[str, Any]:
    scenarios = client.get(f"{SIM}/scenarios").json()["scenarios"]
    found: dict[str, Any] = next(s for s in scenarios if s["source_call_id"] == call_id)
    return found


def play(client: TestClient, case: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"{SIM}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": [case["id"]]})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = client.get(f"{SIM}/calls/sim-{response.json()['run_id']}-{case['key']}-1").json()
    return body


def rms(samples: array.array, start: float, end: float, rate: int) -> float:
    part = samples[int(start * rate) : int(end * rate)]
    return math.sqrt(sum(v * v for v in part) / max(1, len(part)))


def read_wav(content: bytes, tmp: Path) -> tuple[array.array, int]:
    path = tmp / "replay.wav"
    path.write_bytes(content)
    with wave.open(str(path), "rb") as handle:
        samples = array.array("h", handle.readframes(handle.getnframes()))
        return samples, handle.getframerate()


# ── importing ────────────────────────────────────────────────────────────


def test_importing_adds_the_calls_to_the_call_list_with_playable_recordings(
    client: TestClient, real_calls: Path
) -> None:
    make_call(real_calls, "call-flac")
    make_call(real_calls, "call-mkv", channel="playground", original="original.mkv")

    body = imported(client)

    assert sorted(body["imported"]) == ["call-flac", "call-mkv"] and body["errors"] == []
    listed = {c["call_id"]: c for c in client.get(f"{CALLS}/calls?per_page=50").json()["data"]}
    assert listed["call-flac"]["channel"] == "plivo" and listed["call-mkv"]["channel"] == "playground"
    for call_id in ("call-flac", "call-mkv"):
        response = client.get(f"{CALLS}/recordings/{call_id}")
        assert response.status_code == 200 and response.content[:4] == b"fLaC"


def test_importing_twice_adds_nothing(client: TestClient, real_calls: Path) -> None:
    make_call(real_calls, "call-flac")
    imported(client)

    second = imported(client)

    assert second["imported"] == [] and second["skipped"] == ["call-flac"]
    total = client.get(f"{CALLS}/calls?per_page=50").json()["total"]
    cases = [s for s in client.get(f"{SIM}/scenarios").json()["scenarios"] if s["source_call_id"] == "call-flac"]
    assert total == 1 and len(cases) == 1


def test_an_imported_call_becomes_a_strict_replay_case_with_its_real_timing(
    client: TestClient, real_calls: Path
) -> None:
    make_call(real_calls, "call-flac")
    imported(client)

    case = case_of(client, "call-flac")

    assert case["replay_mode"] == "strict" and case["character"] == "orig" and "real" in case["tags"]
    assert case["user_script"] == ["customer line 2", "customer line 4"]
    assert [(t["text"], t["start"], t["end"]) for t in case["customer_turns"]] == [
        ("customer line 2", 4.2, 5.2), ("customer line 4", 7.5, 8.1),
    ]
    assert case["expected_tool_calls"] == [] and case["forbidden_tool_calls"] == []


def test_the_real_tool_names_are_mocked_and_names_that_are_not_valid_are_skipped(
    client: TestClient, real_calls: Path
) -> None:
    tools = [
        {"name": "book_slot", "arguments": {"day": "tue"}, "at": 3.0},
        {"name": "book_slot", "arguments": {"day": "wed"}, "at": 4.0},
        {"name": "Not A Name!", "arguments": {}, "at": 5.0},
        {"name": None, "arguments": {}, "at": 6.0},
    ]
    make_call(real_calls, "call-flac", tools=tools)
    imported(client)

    case = case_of(client, "call-flac")

    assert [m["name"] for m in case["mocked_tools"]] == ["book_slot"]


def test_clips_the_preparation_flagged_as_doubtful_are_flagged_on_the_case(
    client: TestClient, real_calls: Path
) -> None:
    make_call(real_calls, "call-flac")
    imported(client)

    case = case_of(client, "call-flac")

    assert [t["suspect"] for t in case["customer_turns"]] == [False, True]


# ── the customer's clips ─────────────────────────────────────────────────


def test_each_customer_turn_can_be_played_from_the_case(client: TestClient, real_calls: Path) -> None:
    make_call(real_calls, "call-flac")
    imported(client)
    case = case_of(client, "call-flac")

    first = client.get(f"{SIM}/scenarios/{case['id']}/turns/1/audio")
    second = client.get(f"{SIM}/scenarios/{case['id']}/turns/2/audio")

    assert first.status_code == 200 and first.headers["content-type"] == "audio/flac"
    assert first.content == (real_calls / "call-flac" / "turn-02-customer.flac").read_bytes()
    assert second.content == (real_calls / "call-flac" / "turn-04-customer.flac").read_bytes()
    assert client.get(f"{SIM}/scenarios/{case['id']}/turns/3/audio").status_code == 404
    assert client.get(f"{SIM}/scenarios/9999/turns/1/audio").status_code == 404


# ── replaying ────────────────────────────────────────────────────────────


def test_a_simulated_call_contains_the_real_customer_audio_at_their_original_times(
    client: TestClient, db: Session, real_calls: Path, tmp_path: Path
) -> None:
    add_rule(db, provider="mock")
    make_call(real_calls, "call-flac")
    imported(client)
    case = case_of(client, "call-flac")

    detail = play(client, case)
    samples, rate = read_wav(client.get(f"{SIM}/audio/{detail['call_id']}").content, tmp_path)

    assert [(t["start"], t["end"]) for t in detail["turns"] if t["speaker"] == "customer"] == [(4.2, 5.2), (7.5, 8.1)]
    for turn in case["customer_turns"]:
        real_clip = 8000 / math.sqrt(2)  # the clip is a 1 kHz sine of amplitude 8000
        assert rms(samples, turn["start"] + 0.05, turn["end"] - 0.05, rate) == pytest.approx(real_clip, rel=0.2)
    spoken = [(t["start"], t["end"]) for t in detail["turns"]]
    quiet = [
        i for i in range(0, len(samples), rate // 20)
        if not any(s - 0.1 <= i / rate <= e + 0.1 for s, e in spoken)
    ]
    assert quiet and max(abs(samples[i]) for i in quiet) < 150  # between the turns there is silence


def test_a_missing_clip_does_not_stop_the_replay(
    client: TestClient, db: Session, real_calls: Path, tmp_path: Path
) -> None:
    add_rule(db, provider="mock")
    make_call(real_calls, "call-flac")
    imported(client)
    case = case_of(client, "call-flac")
    (real_calls / "call-flac" / "turn-02-customer.flac").unlink()

    detail = play(client, case)
    samples, rate = read_wav(client.get(f"{SIM}/audio/{detail['call_id']}").content, tmp_path)

    assert detail["status"] in ("passed", "failed")
    assert rms(samples, 7.55, 8.05, rate) > 4000  # the clip that is still there plays
    assert rms(samples, 4.25, 5.15, rate) < 1000  # the missing one is silent


# ── problems ─────────────────────────────────────────────────────────────


def test_a_broken_folder_is_reported_and_the_others_still_import(client: TestClient, real_calls: Path) -> None:
    make_call(real_calls, "call-flac")
    broken = real_calls / "call-broken"
    broken.mkdir()
    (broken / "call.json").write_text("{ this is not json")
    (real_calls / "call-empty").mkdir()

    body = imported(client)

    assert body["imported"] == ["call-flac"]
    assert sorted(e["folder"] for e in body["errors"]) == ["call-broken"]
    assert body["errors"][0]["message"]


def test_a_missing_real_calls_folder_is_a_clear_error(
    client: TestClient, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "real_calls_dir", tmp_path / "nowhere")

    response = client.post(IMPORT)

    assert response.status_code == 422 and "real_calls" in response.json()["detail"].lower().replace(" ", "_")
