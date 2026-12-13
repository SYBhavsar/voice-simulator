"""Run robustness (docs/test-automation/RUN-TODO.md, phase 1): preflight, stop, resume after a restart, per-call
timeout, real stages, error classes, actual cost, duplicate guard, retry, continue after the cap, honest estimates.

TestClient runs a run's background task before it answers, so a run that must be stopped half-way is started
through the service in a thread, exactly as the route's background task does it.
"""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.gaf.models import GafLlmLog
from app.main import app
from app.models import ScenarioRecording, SimulatedCall, VoiceEvalRun, VoiceEvalRunResult
from app.services import simulation as svc
from app.services.rules import get_voice_judge_rule
from app.simulation import factory as sim_factory
from app.simulation.base import Scenario, SimulationOutput
from app.simulation.mock import render_call
from tests.conftest import GAF_ORG, ORG, add_rule
from tests.test_concurrency_spend_api import estimate, make_scenarios, set_cost, start

API = "/api/v1/simulations"


def env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key.upper(), value)
    get_settings.cache_clear()


def agent(
    on_call: Callable[[Scenario], None] | None = None, extra: dict[str, Any] | None = None
) -> Callable[..., SimulationOutput]:
    """A stand-in agent for the offline tests: the mock caller's call, after ``on_call`` has had its say."""

    def play(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
        if on_call:
            on_call(scenario)
        out = render_call(scenario, scenario_id, agent_version, [("book_slot", {})], b"\x01" * 32, 0.5)
        return replace(out, conversation=replace(out.conversation, extra={**out.conversation.extra, **(extra or {})}))

    return play


def install(monkeypatch: pytest.MonkeyPatch, simulator: Callable[..., SimulationOutput]) -> None:
    monkeypatch.setitem(sim_factory._SIMULATORS, "mock", simulator)


def results(db: Session, run_id: int) -> list[VoiceEvalRunResult]:
    db.expire_all()
    return list(db.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id)))


def calls(db: Session, run_id: int) -> dict[str, SimulatedCall]:
    db.expire_all()
    rows = db.scalars(select(SimulatedCall).where(SimulatedCall.run_id == run_id).order_by(SimulatedCall.id))
    return {c.scenario_key: c for c in rows}


def open_run(
    factory: sessionmaker[Session], ids: list[int], trials: int = 1, **options: Any
) -> tuple[int, Callable[[], None]]:
    """A run opened through the service, and the function that plays it (what the route's background task runs)."""
    with factory() as session:
        run, rule, jobs = svc.start_simulation_run(
            session, ORG, 1, "agent-v1", trials, ids, "generated", options.get("max_concurrent", 1),
            options.get("spend_cap"),
        )
        run_id = run.id
    return run_id, lambda: svc.execute_simulation_run(factory, ORG, run_id, rule, "agent-v1", jobs, "generated")


def detail(client: TestClient, run_id: int) -> dict[str, Any]:
    body: dict[str, Any] = client.get(f"{API}/runs/{run_id}").json()
    return body


def add_cost(settings: Settings, call_id: str, nanos: int | None, turn: int = 1) -> None:
    """What GAF's own pricing wrote for a voice call, one row per turn."""
    engine = create_engine(settings.gaf_db_url)
    with Session(engine) as gaf:
        gaf.add(GafLlmLog(organization_id=GAF_ORG, source="voice", turn_key=f"voice:{call_id}:{turn}", cost_nanos=nanos))
        gaf.commit()
    engine.dispose()


def token(expires_in: int) -> str:
    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    return f"{part({'alg': 'HS256'})}.{part({'exp': int(time.time()) + expires_in})}.sig"


@contextmanager
def listening() -> Iterator[int]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    try:
        yield int(sock.getsockname()[1])
    finally:
        sock.close()


def closed_port() -> int:
    with listening() as port:
        return port


# ── 2. preflight ─────────────────────────────────────────────────────────


def live_env(monkeypatch: pytest.MonkeyPatch, port: int, **over: str) -> None:
    env(
        monkeypatch, **{
            "simulator_provider": "gaf", "gaf_token": token(3600), "gaf_ws_url": f"ws://127.0.0.1:{port}/voice/ws",
            "gemini_api_key": "key", **over,
        },
    )


def preflight(client: TestClient, **params: Any) -> dict[str, Any]:
    response = client.get(f"{API}/preflight", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def check(body: dict[str, Any], key: str) -> dict[str, Any]:
    found: dict[str, Any] = next(c for c in body["checks"] if c["key"] == key)
    return found


def test_preflight_passes_when_everything_is_in_place(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    with listening() as port:
        live_env(monkeypatch, port)
        body = preflight(client)

    assert body["ok"] is True
    assert [c["key"] for c in body["checks"]] == ["gaf_token", "gaf_socket", "gemini_key", "judge_rule"]
    assert all(c["ok"] for c in body["checks"])


def test_preflight_names_a_missing_gaf_token(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    add_rule(db, provider="mock")
    with listening() as port:
        live_env(monkeypatch, port, gaf_token="")
        body = preflight(client)

    assert body["ok"] is False
    assert check(body, "gaf_token")["ok"] is False
    assert "GAF_TOKEN" in check(body, "gaf_token")["reason"]


def test_preflight_names_an_expired_gaf_token(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    add_rule(db, provider="mock")
    with listening() as port:
        live_env(monkeypatch, port, gaf_token=token(-60))
        body = preflight(client)

    assert check(body, "gaf_token")["ok"] is False
    assert "expired" in check(body, "gaf_token")["reason"]


def test_preflight_names_an_unreachable_gaf_socket(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    live_env(monkeypatch, closed_port())
    body = preflight(client)

    assert body["ok"] is False
    assert check(body, "gaf_socket")["ok"] is False
    assert "127.0.0.1" in check(body, "gaf_socket")["reason"]


def test_preflight_names_a_missing_gemini_key(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    add_rule(db, provider="mock")
    with listening() as port:
        live_env(monkeypatch, port, gemini_api_key="")
        body = preflight(client)

    assert check(body, "gemini_key")["ok"] is False
    assert "GEMINI_API_KEY" in check(body, "gemini_key")["reason"]


def test_preflight_names_a_missing_judge_rule(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    with listening() as port:
        live_env(monkeypatch, port)
        body = preflight(client)

    assert body["ok"] is False
    assert check(body, "judge_rule")["ok"] is False
    assert "Eval Settings" in check(body, "judge_rule")["reason"]


def test_preflight_does_not_ask_for_the_live_caller_when_the_run_plays_recordings(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    live_env(monkeypatch, closed_port(), gaf_token="", gemini_api_key="")

    body = preflight(client, input="recorded")

    assert body["ok"] is True
    assert "not needed" in check(body, "gaf_socket")["reason"].lower()


def test_preflight_reports_the_limits_the_setup_screen_enforces(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    env(monkeypatch, sim_max_concurrent="4")

    assert preflight(client)["limits"] == {"max_concurrent": 4, "max_trials": 10}


# ── 5. server-side limits ────────────────────────────────────────────────


def test_trials_go_up_to_ten_and_no_further(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 1)

    assert start(client, ids, trials=10).status_code == 200
    assert start(client, ids, trials=11).status_code == 422
    assert client.get(f"{API}/estimate", params={"trials": 11, "scenario_ids": ids}).status_code == 422


def test_concurrency_above_the_configured_maximum_cannot_be_started_or_estimated(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    env(monkeypatch, sim_max_concurrent="3")
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 1)

    refused = start(client, ids, max_concurrent=4)

    assert refused.status_code == 422 and "3" in refused.json()["detail"]
    assert client.get(f"{API}/estimate", params={"max_concurrent": 4, "scenario_ids": ids}).status_code == 422
    assert start(client, ids, max_concurrent=3).status_code == 200


def test_a_run_starts_without_naming_an_agent_version(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 1)

    response = client.post(f"{API}/runs", json={"trials": 1, "scenario_ids": ids})

    assert response.status_code == 200, response.text
    assert detail(client, response.json()["run_id"])["status"] == "completed"


# ── 14. the real stage of each call ──────────────────────────────────────


def test_every_call_is_queued_until_it_is_played(factory: sessionmaker[Session], client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 2)

    run_id, _play = open_run(factory, ids)

    assert {c.stage for c in calls(db, run_id).values()} == {"queued"}
    shown = detail(client, run_id)
    assert [c["stage"] for c in shown["calls"]] == ["queued", "queued"]
    assert [c["status"] for c in shown["calls"]] == ["queued", "queued"]


def test_a_call_moves_through_calling_recording_scoring_and_scored(
    factory: sessionmaker[Session], client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 1)
    seen: list[str] = []

    def stage() -> str:
        with factory() as session:
            return str(session.scalars(select(SimulatedCall.stage)).one())

    install(monkeypatch, agent(lambda _s: seen.append(stage())))
    real_tone, real_judge = svc.write_tone_wav, svc.evaluate_simulated_call
    monkeypatch.setattr(svc, "write_tone_wav", lambda *a, **k: (seen.append(stage()), real_tone(*a, **k))[1])
    monkeypatch.setattr(svc, "evaluate_simulated_call", lambda *a, **k: (seen.append(stage()), real_judge(*a, **k))[1])
    run_id, play = open_run(factory, ids)

    play()

    assert seen == ["calling", "recording", "scoring"]
    assert next(iter(calls(db, run_id).values())).stage == "scored"


# ── 16. error classes ────────────────────────────────────────────────────


def raising(exc: Exception) -> Callable[..., SimulationOutput]:
    def play(**_: Any) -> SimulationOutput:
        raise exc

    return play


@pytest.mark.parametrize(("exc", "expected"), [
    (OSError("Connect call failed ('127.0.0.1', 8005)"), "gaf_unreachable"),
    (TimeoutError("took too long"), "timeout"),
    (RuntimeError("cannot reach the voice agent at ws://x: ConnectionRefusedError"), "gaf_unreachable"),
    (RuntimeError("cannot start the Gemini Live session (m): 429"), "caller_failed"),
    (RuntimeError("something odd"), "other"),
])
def test_a_failed_call_is_classified_and_keeps_its_raw_text(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, exc: Exception, expected: str
) -> None:
    add_rule(db, provider="mock")
    install(monkeypatch, raising(exc))
    ids = make_scenarios(client, 1)

    run_id = start(client, ids).json()["run_id"]
    shown = detail(client, run_id)

    call = shown["calls"][0]
    assert (call["status"], call["error_class"]) == ("errored", expected)
    assert str(exc) in call["error"]
    assert shown["error_groups"][0]["error_class"] == expected and shown["error_groups"][0]["count"] == 1


def test_errors_are_grouped_by_class_with_counts(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    install(monkeypatch, raising(OSError("Connect call failed")))
    ids = make_scenarios(client, 5)

    shown = detail(client, start(client, ids).json()["run_id"])

    assert shown["error_groups"] == [{"error_class": "gaf_unreachable", "label": "GAF unreachable", "count": 5}]


def test_a_blocked_tool_is_classified_as_blocked(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    add_rule(db, provider="mock")
    def calls_a_tool_nobody_mocked(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> Any:
        return render_call(scenario, scenario_id, agent_version, [("wipe_database", {})], b"\x01" * 32, 0.5)

    install(monkeypatch, calls_a_tool_nobody_mocked)
    ids = make_scenarios(client, 1)

    call = detail(client, start(client, ids).json()["run_id"])["calls"][0]

    assert call["error_class"] == "tool_blocked"


def test_a_judge_failure_is_classified_as_judge_failure(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    install(monkeypatch, agent())
    monkeypatch.setattr(svc, "evaluate_simulated_call", raising(RuntimeError("judge exploded")))
    ids = make_scenarios(client, 1)

    call = detail(client, start(client, ids).json()["run_id"])["calls"][0]

    assert (call["status"], call["error_class"]) == ("errored", "judge_failure")


# ── 10. per-call timeout ─────────────────────────────────────────────────


def test_a_call_over_the_limit_is_marked_timed_out_and_its_worker_is_freed(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    env(monkeypatch, sim_call_timeout_seconds="0.3")
    add_rule(db, provider="mock")
    hung = threading.Event()

    def sometimes_hangs(scenario: Scenario) -> None:
        if scenario.key == "case_0":
            hung.wait(5)

    install(monkeypatch, agent(sometimes_hangs))
    ids = make_scenarios(client, 3)
    began = time.monotonic()

    shown = detail(client, start(client, ids, max_concurrent=1).json()["run_id"])
    hung.set()

    assert time.monotonic() - began < 4  # the one worker moved on to the next cases
    assert [c["status"] for c in shown["calls"]].count("errored") == 1
    timed_out = next(c for c in shown["calls"] if c["status"] == "errored")
    assert (timed_out["error_class"], "Timed out" in timed_out["error"]) == ("timeout", True)
    assert shown["status"] == "completed"


def test_the_default_timeout_grows_with_the_script_length() -> None:
    settings = Settings()
    short = svc.call_timeout(settings, 2)
    long = svc.call_timeout(settings, 12)

    assert long > short > 0
    assert svc.call_timeout(Settings(sim_call_timeout_seconds=5), 12) == 5


# ── 8. stop a run ────────────────────────────────────────────────────────


def test_stopping_a_run_skips_queued_calls_lets_the_live_call_finish_and_ends_cancelled(
    factory: sessionmaker[Session], client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 3)
    on_the_line, release = threading.Event(), threading.Event()

    def hold(scenario: Scenario) -> None:
        on_the_line.set()
        release.wait(5)

    install(monkeypatch, agent(hold))
    run_id, play = open_run(factory, ids)
    worker = threading.Thread(target=play)
    worker.start()
    assert on_the_line.wait(5)

    stopped = client.post(f"{API}/runs/{run_id}/cancel")
    assert stopped.status_code == 200 and stopped.json()["status"] == "cancelling"
    release.set()
    worker.join(10)

    shown = detail(client, run_id)
    assert shown["status"] == "cancelled"
    by_case = {c["scenario_key"]: c for c in shown["calls"]}
    assert by_case["case_0"]["status"] == "passed"  # on the line when stopped, so it finished
    assert [by_case[k]["status"] for k in ("case_1", "case_2")] == ["skipped", "skipped"]
    assert [by_case[k]["error"] for k in ("case_1", "case_2")] == ["Cancelled", "Cancelled"]
    assert shown["cancelled_calls"] == 2 and shown["skipped_calls"] == 0


def test_a_finished_run_cannot_be_stopped(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    run_id = start(client, make_scenarios(client, 1)).json()["run_id"]

    assert client.post(f"{API}/runs/{run_id}/cancel").status_code == 409
    assert client.post(f"{API}/runs/99999/cancel").status_code == 404


# ── 7. a restart mid-run ─────────────────────────────────────────────────


def test_a_restart_marks_an_orphaned_run_interrupted_and_resume_plays_only_the_missing_calls(
    factory: sessionmaker[Session], client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 3)
    played: list[str] = []
    install(monkeypatch, agent(lambda s: played.append(s.key)))
    run_id, _play = open_run(factory, ids)
    with factory() as session:  # one call got played before the server died
        rule = get_voice_judge_rule(session, ORG)
        assert rule is not None
        svc.execute_simulation_run(factory, ORG, run_id, rule, "agent-v1", [(ids[0], 1)], "generated")
    played.clear()

    svc.mark_orphaned_runs(factory)

    assert detail(client, run_id)["status"] == "interrupted"
    assert {c["status"] for c in detail(client, run_id)["calls"]} == {"passed", "interrupted"}
    resumed = client.post(f"{API}/runs/{run_id}/resume")
    assert resumed.status_code == 200, resumed.text
    assert sorted(played) == ["case_1", "case_2"]  # the played call is not played again
    shown = detail(client, run_id)
    assert (shown["status"], len(results(db, run_id))) == ("completed", 3)


def test_starting_the_app_marks_runs_left_running_as_interrupted(
    factory: sessionmaker[Session], client: TestClient, db: Session
) -> None:
    add_rule(db, provider="mock")
    run_id, _play = open_run(factory, make_scenarios(client, 2))

    with TestClient(app):  # a new process starting up
        pass

    assert detail(client, run_id)["status"] == "interrupted"


def test_a_run_that_is_not_interrupted_cannot_be_resumed(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    run_id = start(client, make_scenarios(client, 1)).json()["run_id"]

    assert client.post(f"{API}/runs/{run_id}/resume").status_code == 409


def test_an_interrupted_run_can_be_stopped_for_good(
    factory: sessionmaker[Session], client: TestClient, db: Session
) -> None:
    add_rule(db, provider="mock")
    run_id, _play = open_run(factory, make_scenarios(client, 2))
    svc.mark_orphaned_runs(factory)

    assert client.post(f"{API}/runs/{run_id}/cancel").json()["status"] == "cancelled"
    assert {c["error"] for c in detail(client, run_id)["calls"]} == {"Cancelled"}


# ── 9. retry errored calls ───────────────────────────────────────────────


def test_retrying_replays_only_the_errored_calls_into_the_same_run(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="mock")
    flaky = {"fail": True}
    played: list[str] = []

    def sometimes(scenario: Scenario) -> None:
        played.append(scenario.key)
        if scenario.key == "case_1" and flaky["fail"]:
            raise OSError("Connect call failed")

    install(monkeypatch, agent(sometimes))
    ids = make_scenarios(client, 3)
    run_id = start(client, ids).json()["run_id"]
    before = detail(client, run_id)
    assert (before["failed_calls"] + before["passed_calls"], before["retryable_calls"]) == (2, 1)
    flaky["fail"] = False
    played.clear()

    retried = client.post(f"{API}/runs/{run_id}/retry")

    assert retried.status_code == 200, retried.text
    assert played == ["case_1"]
    after = detail(client, run_id)
    assert (after["status"], after["retryable_calls"], len(after["calls"]), len(results(db, run_id))) == ("completed", 0, 3, 3)
    assert after["passed_calls"] + after["failed_calls"] == 3
    assert next(c for c in after["calls"] if c["scenario_key"] == "case_1")["status"] in ("passed", "failed")


def test_there_is_nothing_to_retry_in_a_clean_run(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    run_id = start(client, make_scenarios(client, 1)).json()["run_id"]

    assert client.post(f"{API}/runs/{run_id}/retry").status_code == 409


# ── 12. continue after the cap ───────────────────────────────────────────


def test_continuing_with_a_higher_cap_plays_only_the_skipped_calls(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    played: list[str] = []
    install(monkeypatch, agent(lambda s: played.append(s.key)))
    ids = make_scenarios(client, 5)
    run_id = start(client, ids, spend_cap=2.5).json()["run_id"]
    assert detail(client, run_id)["status"] == "capped"
    played.clear()

    too_low = client.post(f"{API}/runs/{run_id}/continue", json={"spend_cap": 2.0})
    continued = client.post(f"{API}/runs/{run_id}/continue", json={"spend_cap": 10.0})

    assert too_low.status_code == 422 and continued.status_code == 200, continued.text
    assert sorted(played) == ["case_2", "case_3", "case_4"]
    shown = detail(client, run_id)
    assert (shown["status"], shown["spent"], shown["spend_cap"], shown["skipped_calls"]) == ("completed", 5.0, 10.0, 0)
    assert len(shown["calls"]) == 5 and len(results(db, run_id)) == 5


def test_only_a_capped_run_can_be_continued(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    run_id = start(client, make_scenarios(client, 1)).json()["run_id"]

    assert client.post(f"{API}/runs/{run_id}/continue", json={"spend_cap": 9}).status_code == 409


# ── 11. actual spend ─────────────────────────────────────────────────────


def test_spend_is_the_sum_of_what_gaf_priced_each_call_with_the_estimate_only_as_a_fallback(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    install(monkeypatch, agent(extra={"gaf_call_id": "wsvoice_priced"}))
    add_cost(settings, "wsvoice_priced", 150_000_000, turn=1)
    add_cost(settings, "wsvoice_priced", 100_000_000, turn=2)
    ids = make_scenarios(client, 2)
    install(monkeypatch, _priced_first_only(ids))

    shown = detail(client, start(client, ids).json()["run_id"])

    assert shown["calls"][0]["cost"] == pytest.approx(0.25)
    assert shown["calls"][1]["cost"] is None  # GAF has not priced it: the flat estimate stands in
    assert shown["spent"] == pytest.approx(0.25 + 1.0)


def _priced_first_only(_ids: list[int]) -> Callable[..., SimulationOutput]:
    def play(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
        gaf_id = "wsvoice_priced" if scenario.key == "case_0" else "wsvoice_unpriced"
        return agent(extra={"gaf_call_id": gaf_id})(
            scenario=scenario, scenario_id=scenario_id, agent_version=agent_version, trial=trial
        )

    return play


def test_a_call_with_an_unpriced_turn_is_not_costed_from_the_rest(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    install(monkeypatch, agent(extra={"gaf_call_id": "wsvoice_part"}))
    add_cost(settings, "wsvoice_part", 150_000_000, turn=1)
    add_cost(settings, "wsvoice_part", None, turn=2)  # unpriced is never free
    ids = make_scenarios(client, 1)

    shown = detail(client, start(client, ids).json()["run_id"])

    assert shown["calls"][0]["cost"] is None and shown["spent"] == pytest.approx(1.0)


# ── 13. duplicate runs ───────────────────────────────────────────────────


def test_an_identical_run_started_within_the_window_is_rejected(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    env(monkeypatch, sim_duplicate_window_seconds="60")
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 2)

    first = start(client, ids, trials=2)
    again = start(client, ids, trials=2)
    different = start(client, ids, trials=3)

    assert (first.status_code, again.status_code, different.status_code) == (200, 409, 200)
    assert str(first.json()["run_id"]) in again.json()["detail"]
    assert len(client.get(f"{API}/runs").json()["runs"]) == 2


def test_a_double_click_creates_one_run(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    env(monkeypatch, sim_duplicate_window_seconds="60")
    add_rule(db, provider="mock")
    install(monkeypatch, agent(lambda _s: time.sleep(0.2)))
    ids = make_scenarios(client, 1)
    codes: list[int] = []

    def click() -> None:
        codes.append(start(client, ids).status_code)

    threads = [threading.Thread(target=click) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]

    assert sorted(codes) == [200, 409]
    assert len(client.get(f"{API}/runs").json()["runs"]) == 1


def test_a_run_may_repeat_once_the_window_has_passed(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    env(monkeypatch, sim_duplicate_window_seconds="0.2")
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 1)
    assert start(client, ids).status_code == 200
    time.sleep(0.3)

    assert start(client, ids).status_code == 200


# ── 3 and 4. estimates ───────────────────────────────────────────────────


def play_one_priced_case(
    client: TestClient, ids: list[int], settings: Settings, monkeypatch: pytest.MonkeyPatch, nanos: int
) -> None:
    """Only the first case is played, and GAF priced it."""
    install(monkeypatch, _timed_priced(0.3))
    add_cost(settings, "wsvoice_priced", nanos)
    assert start(client, ids[:1]).status_code == 200


def _timed_priced(seconds: float) -> Callable[..., SimulationOutput]:
    return agent(lambda _s: time.sleep(seconds), extra={"gaf_call_id": "wsvoice_priced"})


def test_the_estimate_comes_from_what_the_same_case_cost_and_took_before(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 2)
    flat = estimate(client, ids[:1], trials=2)

    play_one_priced_case(client, ids, settings, monkeypatch, 200_000_000)
    past = estimate(client, ids[:1], trials=2)

    assert flat["basis"] == "flat" and flat["cost_low"] == pytest.approx(2.0)
    assert past["basis"] == "past_calls" and past["past_calls"] == 1
    assert past["cost_low"] == pytest.approx(0.4)
    assert past["cost_high"] >= past["cost_low"]
    assert 0 < past["seconds"] < 60


def test_a_case_with_no_history_borrows_from_its_characters_past_calls(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_cost(monkeypatch, 1.0)
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 2)  # both cases share the default character
    play_one_priced_case(client, ids, settings, monkeypatch, 200_000_000)

    borrowed = estimate(client, ids[1:], trials=1)

    assert borrowed["basis"] == "past_calls"
    assert borrowed["cost_low"] == pytest.approx(0.2)


def test_the_recorded_estimate_counts_only_cases_with_a_recording_and_matches_the_run(
    client: TestClient, db: Session
) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 3)
    db.add(ScenarioRecording(
        organization_id=ORG, scenario_key="case_1", agent_version="rec-v1", label="take 1",
        recording_path="x.wav", placeholder_audio=True, duration_seconds=1, turns=None, tool_calls=[],
        source_file="a.json", created_at=datetime.now(UTC),
    ))
    db.commit()

    shown = estimate(client, ids, trials=2, input="recorded", agent_version="rec-v1")
    run = client.post(
        f"{API}/runs", json={"agent_version": "rec-v1", "trials": 2, "scenario_ids": ids, "input": "recorded"}
    )

    assert shown["calls"] == 2 and shown["cost_low"] == pytest.approx(2 * get_settings().sim_cost_per_call)
    assert run.json()["call_count"] == shown["calls"]


def test_a_recorded_estimate_needs_the_agent_version_of_the_recordings(client: TestClient) -> None:
    ids = make_scenarios(client, 1)

    assert client.get(f"{API}/estimate", params={"input": "recorded", "scenario_ids": ids}).status_code == 422


def test_recorded_estimate_is_zero_calls_when_nothing_was_recorded_for_the_version(client: TestClient) -> None:
    ids = make_scenarios(client, 2)

    shown = estimate(client, ids, trials=3, input="recorded", agent_version="none-v1")

    assert shown["calls"] == 0 and shown["cost_low"] == 0


def test_every_run_keeps_working_with_its_estimate_untouched_by_a_deleted_case(
    factory: sessionmaker[Session], client: TestClient, db: Session
) -> None:
    add_rule(db, provider="mock")
    ids = make_scenarios(client, 2)
    run_id, play = open_run(factory, ids)
    client.delete(f"{API}/scenarios/{ids[1]}")

    play()

    run = db.get(VoiceEvalRun, run_id)
    db.expire_all()
    assert run is not None and run.status == "completed"
