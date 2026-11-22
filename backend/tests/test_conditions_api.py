"""Step 4 of test automation: realistic conditions injected per scenario. Five environment variables (noise,
second speaker, audio quality, latency, jitter), each on a 0-3 ladder, and four caller behaviors.

Conditions apply to generated calls only. They are injected after the stand-in agent plays, so the tests
use a fixed stand-in agent: two scenarios with the same script differ only by their conditions, and every
difference is measured from the call's turn timings or its rendered WAV.
"""

from __future__ import annotations

import io
import wave
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.conversation import Turn
from app.simulation import factory
from app.simulation.base import Scenario, SimulationOutput
from app.simulation.mock import render_call
from tests.conftest import add_rule

API = "/api/v1/simulations"
FRAME = 320  # 20 ms at the 16 kHz the simulator renders

CLEAN = {"noise": 0, "second_speaker": 0, "codec": 0, "latency": 0, "jitter": 0, "behaviors": [], "ambient": None, "both_ways": False, "accent": None}


# ── helpers ──────────────────────────────────────────────────────────────


def fixed_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    def simulator(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
        return render_call(scenario, scenario_id, agent_version, [("book_slot", {})], b"\x01" * 32, 0.5)

    monkeypatch.setitem(factory._SIMULATORS, "mock", simulator)


def make_scenario(client: TestClient, key: str, **conditions: Any) -> int:
    body: dict[str, Any] = {
        "key": key, "title": key.title(), "persona": "A caller.", "goal": "Get it done.",
        "user_script": ["First request.", "Second request.", "Third request."],
        "expected_tool_calls": [{"name": "book_slot", "arguments": {}}],
    }
    if conditions:
        body["conditions"] = {**CLEAN, **conditions}
    response = client.post(f"{API}/scenarios", json=body)
    assert response.status_code == 200, response.text
    scenario_id: int = response.json()["id"]
    return scenario_id


def run(client: TestClient, ids: list[int]) -> int:
    response = client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 1, "scenario_ids": ids})
    assert response.status_code == 200, response.text
    run_id: int = response.json()["run_id"]
    return run_id


def call(client: TestClient, run_id: int, key: str) -> dict[str, Any]:
    body: dict[str, Any] = client.get(f"{API}/calls/sim-{run_id}-{key}-1").json()
    return body


def gaps(detail: dict[str, Any], speaker: str) -> list[float]:
    turns = detail["turns"]
    return [turns[i]["start"] - turns[i - 1]["end"] for i in range(1, len(turns)) if turns[i]["speaker"] == speaker]


def durations(detail: dict[str, Any], speaker: str) -> list[float]:
    return [t["end"] - t["start"] for t in detail["turns"] if t["speaker"] == speaker]


def frames_of(client: TestClient, run_id: int, key: str) -> list[list[int]]:
    audio = client.get(f"{API}/audio/sim-{run_id}-{key}-1")
    assert audio.status_code == 200
    with wave.open(io.BytesIO(audio.content)) as wav:
        raw = wav.readframes(wav.getnframes())
    samples = [int.from_bytes(raw[i:i + 2], "little", signed=True) for i in range(0, len(raw) - 1, 2)]
    return [samples[i:i + FRAME] for i in range(0, len(samples) - FRAME + 1, FRAME)]


def noise_floor(frames: list[list[int]]) -> float:
    """RMS of the quietest 5% of 20 ms frames: what is left when the signal itself is near silent."""
    rms = sorted((sum(s * s for s in f) / len(f)) ** 0.5 for f in frames)
    quiet = rms[: max(1, len(rms) // 20)]
    return float(sum(quiet) / len(quiet))


def dropped_share(frames: list[list[int]]) -> float:
    return sum(1 for f in frames if not any(f)) / len(frames)


def ladder(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, variable: str) -> tuple[int, list[str]]:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    keys = [f"{variable}_{level}" for level in range(4)]
    ids = [make_scenario(client, key, **{variable: level}) for level, key in enumerate(keys)]
    return run(client, ids), keys


# ── declaring conditions ─────────────────────────────────────────────────


def test_a_scenario_defaults_to_a_clean_line(client: TestClient) -> None:
    make_scenario(client, "plain")

    listed = client.get(f"{API}/scenarios").json()["scenarios"]

    assert listed[0]["conditions"] == CLEAN


@pytest.mark.parametrize("bad", [{"noise": 4}, {"latency": -1}, {"behaviors": ["dances"]}])
def test_a_level_outside_the_ladder_or_an_unknown_behavior_is_rejected(
    client: TestClient, bad: dict[str, Any]
) -> None:
    response = client.post(f"{API}/scenarios", json={
        "key": "bad", "title": "Bad", "persona": "A caller.", "goal": "Get it done.", "user_script": ["Hello."],
        "expected_tool_calls": [{"name": "book_slot", "arguments": {}}], "conditions": {**CLEAN, **bad},
    })

    assert response.status_code == 422


def test_the_conditions_are_copied_onto_each_call(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "rough", noise=2, latency=1, behaviors=["silence"])]

    detail = call(client, run(client, ids), "rough")

    assert detail["conditions"] == {**CLEAN, "noise": 2, "latency": 1, "behaviors": ["silence"]}


def test_a_clean_scenario_gives_exactly_the_call_it_gave_before(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "plain")]
    scenario = Scenario(key="plain", title="Plain", persona="", goal="", user_script=("First request.", "Second request.", "Third request."))
    expected: tuple[Turn, ...] = render_call(scenario, "1", "build-a", [("book_slot", {})], b"\x01" * 32, 0.5).conversation.turns

    detail = call(client, run(client, ids), "plain")

    assert [(t["start"], t["end"]) for t in detail["turns"]] == [(t.start, t.end) for t in expected]


# ── network: latency and jitter ──────────────────────────────────────────


@pytest.mark.parametrize(("level", "added"), [(1, 0.2), (2, 0.4), (3, 0.8)])
def test_added_latency_lengthens_every_agent_reply_gap(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, level: int, added: float
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "clean"), make_scenario(client, "slow", latency=level)]

    run_id = run(client, ids)
    clean, slow = call(client, run_id, "clean"), call(client, run_id, "slow")

    deltas = [s - c for s, c in zip(gaps(slow, "agent"), gaps(clean, "agent"), strict=True)]
    assert deltas == [pytest.approx(added, abs=0.02)] * len(deltas)


def test_added_latency_shows_in_the_response_latency_metric(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "clean"), make_scenario(client, "slow", latency=2)]

    run_id = run(client, ids)
    p50 = {k: next(m["value"] for m in call(client, run_id, k)["metrics"] if m["metric"] == "response_latency_p50")
           for k in ("clean", "slow")}

    assert p50["slow"] - p50["clean"] == pytest.approx(0.4, abs=0.05)


def test_jitter_varies_reply_gaps_within_its_bound_and_repeats_exactly(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "clean"), make_scenario(client, "choppy", jitter=3)]

    first, second = run(client, ids), run(client, ids)
    clean, choppy = call(client, first, "clean"), call(client, first, "choppy")

    extra = [c - b for c, b in zip(gaps(choppy, "agent"), gaps(clean, "agent"), strict=True)]
    assert all(-0.001 <= e <= 0.2 + 0.001 for e in extra)
    assert len({round(e, 3) for e in extra}) > 1
    assert call(client, second, "choppy")["turns"] == choppy["turns"]


# ── audio: noise, second speaker, audio quality ──────────────────────────


def test_the_noise_floor_of_the_recording_rises_with_each_noise_level(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id, keys = ladder(client, db, monkeypatch, "noise")

    floors = [noise_floor(frames_of(client, run_id, k)) for k in keys]

    assert floors[0] < 50
    assert floors[0] < floors[1] < floors[2] < floors[3]


def test_a_second_speaker_adds_energy_to_the_quiet_stretches_more_with_each_level(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id, keys = ladder(client, db, monkeypatch, "second_speaker")

    floors = [noise_floor(frames_of(client, run_id, k)) for k in keys]

    assert floors[0] < 50
    assert floors[0] < floors[1] < floors[2] < floors[3]


def test_poor_audio_quality_drops_frames_at_about_three_and_eight_percent(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id, keys = ladder(client, db, monkeypatch, "codec")

    shares = [dropped_share(frames_of(client, run_id, k)) for k in keys]

    assert shares[0] == 0 and shares[1] == 0  # clear, and phone quality without drops
    assert shares[2] == pytest.approx(0.03, abs=0.015)
    assert shares[3] == pytest.approx(0.08, abs=0.02)


# ── behaviors ────────────────────────────────────────────────────────────


def test_goes_silent_adds_a_long_pause_before_a_customer_turn(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "clean"), make_scenario(client, "quiet", behaviors=["silence"])]

    run_id = run(client, ids)

    assert max(gaps(call(client, run_id, "quiet"), "customer")) >= max(gaps(call(client, run_id, "clean"), "customer")) + 1.5


def test_interrupts_makes_a_customer_turn_start_before_the_agent_has_finished(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "clean"), make_scenario(client, "rude", behaviors=["interrupts"])]

    run_id = run(client, ids)

    assert min(gaps(call(client, run_id, "clean"), "customer")) >= 0
    assert min(gaps(call(client, run_id, "rude"), "customer")) < 0


def test_speaks_fast_shortens_every_customer_turn(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "clean"), make_scenario(client, "rushed", behaviors=["fast"])]

    run_id = run(client, ids)
    base, fast = durations(call(client, run_id, "clean"), "customer"), durations(call(client, run_id, "rushed"), "customer")

    assert all(f <= 0.85 * b for f, b in zip(fast, base, strict=True))


def test_changes_mind_adds_a_correction_turn_from_the_customer(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "clean"), make_scenario(client, "fickle", behaviors=["changes"])]

    run_id = run(client, ids)
    clean, fickle = call(client, run_id, "clean"), call(client, run_id, "fickle")

    said = [t["text"] for t in fickle["turns"] if t["speaker"] == "customer"]
    assert len(said) == len(durations(clean, "customer")) + 1
    assert any("actually" in text.lower() for text in said)


# ── verification ─────────────────────────────────────────────────────────


def test_each_condition_is_measured_against_its_target_and_reported_on_the_call(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "harsh", noise=2, second_speaker=1, codec=3, latency=2, jitter=2)]

    detail = call(client, run(client, ids), "harsh")

    checks = {c["condition"]: c for c in detail["conditions_check"]}
    assert set(checks) == {"noise", "second_speaker", "codec", "latency", "jitter"}
    assert all(c["ok"] for c in checks.values())
    assert checks["latency"]["measured"] == pytest.approx(0.4, abs=0.02)


def test_a_clean_call_reports_no_condition_checks(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    ids = [make_scenario(client, "plain")]

    assert call(client, run(client, ids), "plain")["conditions_check"] == []


def test_a_condition_that_misses_its_target_is_flagged(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    fixed_agent(monkeypatch)
    monkeypatch.setattr("app.simulation.conditions.inject_latency", lambda turns, level, seed: turns)
    ids = [make_scenario(client, "slow", latency=3)]

    detail = call(client, run(client, ids), "slow")

    latency = next(c for c in detail["conditions_check"] if c["condition"] == "latency")
    assert latency["ok"] is False
