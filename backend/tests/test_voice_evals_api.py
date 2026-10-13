"""Integration tests: the API against a migrated SQLite database. Only the external judge SDK
clients are faked; the runner, run bookkeeping and routes all run for real."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import VoiceEval, VoiceEvalRun, VoiceEvalRunResult
from tests.conftest import ORG, add_call, add_rule


class FakeGemini:
    """Stands in for ``google.genai.Client``; replies with whatever the test queued."""

    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.models = self

    def generate_content(self, **_: Any) -> Any:
        if isinstance(self.reply, Exception):
            raise self.reply
        return type("Response", (), {"text": self.reply})()


def verdict(passed: bool, transcript: int = 3, errors: list[dict[str, Any]] | None = None) -> str:
    return json.dumps({
        "transcript": [{"speaker": "agent" if i % 2 == 0 else "customer", "text": f"line {i}"} for i in range(transcript)],
        "pass": passed,
        "errors": errors or [],
    })


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch) -> dict[str, FakeGemini]:
    holder: dict[str, FakeGemini] = {}
    monkeypatch.setattr("app.judge.gemini._client", lambda _key: holder["client"])
    return holder


def poll(client: TestClient, run_id: int) -> dict[str, Any]:
    body: dict[str, Any] = client.get(f"/api/v1/voice-evals/runs/{run_id}").json()
    return body


# ── run-now ──────────────────────────────────────────────────────────────


def test_run_now_evaluates_every_unevaluated_recorded_call(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    for cid in ("a", "b"):
        add_call(db, settings, cid)
    add_call(db, settings, "norec", recording=False)

    response = client.post("/api/v1/voice-evals/run-now")

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] is True and body["call_count"] == 2
    run = poll(client, body["run_id"])
    assert run["status"] == "completed"
    assert {r["call_id"] for r in run["results"]} == {"a", "b"}
    assert run["passed_calls"] + run["failed_calls"] == 2


def test_run_now_skips_calls_already_evaluated(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    add_call(db, settings, "a")
    client.post("/api/v1/voice-evals/run-now")

    again = client.post("/api/v1/voice-evals/run-now").json()

    assert again == {"accepted": False, "call_count": 0, "run_id": None, "message": "No recorded calls pending evaluation"}


def test_run_now_requires_an_active_judge(client: TestClient, db: Session, settings: Settings) -> None:
    add_call(db, settings, "a")

    response = client.post("/api/v1/voice-evals/run-now")

    assert response.status_code == 422
    assert "No active voice judge" in response.json()["detail"]


# ── run with selected calls ──────────────────────────────────────────────


def test_run_evaluates_only_the_selected_calls_across_channels(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    add_call(db, settings, "p1")
    add_call(db, settings, "w1", channel="whatsapp")
    add_call(db, settings, "g1", channel="playground")
    add_call(db, settings, "untouched")

    response = client.post("/api/v1/voice-evals/run", json={"call_ids": ["p1", "w1", "g1"]})

    run = poll(client, response.json()["run_id"])
    assert run["trigger"] == "selected" and run["triggered_by"] == "Demo User"
    assert {r["call_id"]: r["channel"] for r in run["results"]} == {"p1": "plivo", "w1": "whatsapp", "g1": "playground"}
    assert db.scalars(select(VoiceEval).where(VoiceEval.call_id == "untouched")).first() is None


def test_run_requires_call_ids(client: TestClient, db: Session) -> None:
    add_rule(db)

    assert client.post("/api/v1/voice-evals/run", json={}).status_code == 422
    assert client.post("/api/v1/voice-evals/run", json={"call_ids": []}).status_code == 422


def test_duplicate_call_ids_in_one_request_count_once(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    add_call(db, settings, "a")

    body = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a", "a"]}).json()

    assert body["call_count"] == 1
    assert poll(client, body["run_id"])["status"] == "completed"


# ── outcomes ─────────────────────────────────────────────────────────────


def test_a_passing_verdict_is_stored_with_its_transcript(
    client: TestClient, db: Session, settings: Settings, gemini: dict[str, FakeGemini]
) -> None:
    add_rule(db, provider="google")
    add_call(db, settings, "a")
    gemini["client"] = FakeGemini(verdict(True, transcript=4))

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]}).json()["run_id"]

    run = poll(client, run_id)
    assert run["results"][0]["status"] == "passed" and run["passed_calls"] == 1
    detail = client.get("/api/v1/voice-evals/a").json()
    assert detail["call"]["evaluated"] is True and detail["call"]["passed"] is True
    assert [t["turn"] for t in detail["transcript"]] == [1, 2, 3, 4]
    assert detail["transcript"][1]["role"] == "user" and detail["transcript"][0]["role"] == "bot"
    assert detail["judge_verdict"] == {"pass": True, "errors": []}


def test_a_failing_verdict_keeps_findings_pinned_to_valid_turns_only(
    client: TestClient, db: Session, settings: Settings, gemini: dict[str, FakeGemini]
) -> None:
    add_rule(db, provider="google")
    add_call(db, settings, "a")
    gemini["client"] = FakeGemini(verdict(False, transcript=3, errors=[
        {"message": "valid turn", "turn": 2},
        {"message": "turn beyond the transcript", "turn": 9},
        {"message": "zero is not a turn", "turn": 0},
        {"message": "no single turn", "turn": None},
    ]))

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]}).json()["run_id"]

    run = poll(client, run_id)
    assert run["results"][0]["status"] == "failed" and run["results"][0]["finding_count"] == 4
    errors = client.get("/api/v1/voice-evals/a").json()["judge_verdict"]["errors"]
    assert [e["turn"] for e in errors] == [2, None, None, None]


def test_a_call_without_a_recording_errors(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    add_call(db, settings, "a", recording=False)

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]}).json()["run_id"]

    result = poll(client, run_id)["results"][0]
    assert result["status"] == "errored" and result["error"] == "call has no recording to judge"
    row = db.scalars(select(VoiceEval).where(VoiceEval.call_id == "a")).one()
    assert row.passed is None and row.judge_verdict is None


def test_a_recording_missing_from_storage_errors(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    add_call(db, settings, "a")
    (settings.storage_dir / "a.wav").unlink()

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]}).json()["run_id"]

    assert "missing from storage" in poll(client, run_id)["results"][0]["error"]


def test_a_recording_over_the_size_cap_errors(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db)
    add_call(db, settings, "a")
    monkeypatch.setattr(settings, "max_recording_mb", 0.000001)

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]}).json()["run_id"]

    result = poll(client, run_id)["results"][0]
    assert result["status"] == "errored" and "above the" in result["error"]


def test_a_judge_failure_errors_the_call_and_the_run_still_completes(
    client: TestClient, db: Session, settings: Settings, gemini: dict[str, FakeGemini]
) -> None:
    add_rule(db, provider="google")
    add_call(db, settings, "a")
    add_call(db, settings, "b")
    gemini["client"] = FakeGemini(RuntimeError("quota exceeded"))

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a", "b"]}).json()["run_id"]

    run = poll(client, run_id)
    assert run["status"] == "completed"
    assert {r["status"] for r in run["results"]} == {"errored"}
    assert "judge failed: quota exceeded" in run["results"][0]["error"]


def test_a_reply_that_is_not_a_verdict_errors(
    client: TestClient, db: Session, settings: Settings, gemini: dict[str, FakeGemini]
) -> None:
    add_rule(db, provider="google")
    add_call(db, settings, "a")
    gemini["client"] = FakeGemini("sorry, I cannot help with that")

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]}).json()["run_id"]

    assert "non-JSON" in poll(client, run_id)["results"][0]["error"]


def test_a_recording_with_no_speech_errors(
    client: TestClient, db: Session, settings: Settings, gemini: dict[str, FakeGemini]
) -> None:
    add_rule(db, provider="google")
    add_call(db, settings, "a")
    gemini["client"] = FakeGemini(verdict(True, transcript=0))

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]}).json()["run_id"]

    result = poll(client, run_id)["results"][0]
    assert result["status"] == "errored" and result["error"] == "recording produced no speech"


def test_a_missing_api_key_errors_instead_of_calling_out(
    client: TestClient, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_rule(db, provider="openai")
    add_call(db, settings, "a")
    monkeypatch.setattr(settings, "openai_api_key", "")

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]}).json()["run_id"]

    assert "OPENAI_API_KEY is not set" in poll(client, run_id)["results"][0]["error"]


def test_a_call_unknown_to_the_org_errors(client: TestClient, db: Session) -> None:
    add_rule(db)

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["ghost"]}).json()["run_id"]

    assert poll(client, run_id)["results"][0]["error"] == "call not found in this org"


def test_a_call_is_skipped_when_the_judge_is_deactivated_before_it_runs(
    client: TestClient, db: Session, settings: Settings
) -> None:
    from app.services.dispatch import execute_run, open_run

    rule = add_rule(db)
    add_call(db, settings, "a")
    run_id = open_run(db, ORG, ["a"], trigger="selected", triggered_by=1)
    rule.status = "inactive"
    db.commit()

    execute_run(lambda: db, ORG, run_id, ["a"])  # type: ignore[arg-type]

    result = db.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run_id)).one()
    assert result.status == "skipped"
    assert db.get(VoiceEvalRun, run_id).status == "completed"  # type: ignore[union-attr]
    assert db.scalars(select(VoiceEval)).first() is None


# ── unique-per-call upsert ───────────────────────────────────────────────


def test_a_rerun_replaces_the_calls_verdict_instead_of_adding_a_row(
    client: TestClient, db: Session, settings: Settings, gemini: dict[str, FakeGemini]
) -> None:
    add_rule(db, provider="google")
    add_call(db, settings, "a")
    gemini["client"] = FakeGemini(verdict(False, errors=[{"message": "bad", "turn": 1}]))
    client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]})

    gemini["client"] = FakeGemini(verdict(True))
    client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]})

    rows = db.scalars(select(VoiceEval).where(VoiceEval.call_id == "a")).all()
    assert len(rows) == 1 and rows[0].passed is True
    assert rows[0].judge_verdict == {"pass": True, "errors": []}


def test_a_rerun_that_errors_clears_the_previous_verdict(
    client: TestClient, db: Session, settings: Settings, gemini: dict[str, FakeGemini]
) -> None:
    add_rule(db, provider="google")
    add_call(db, settings, "a")
    gemini["client"] = FakeGemini(verdict(True))
    client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]})

    gemini["client"] = FakeGemini(RuntimeError("boom"))
    client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]})

    row = db.scalars(select(VoiceEval).where(VoiceEval.call_id == "a")).one()
    db.refresh(row)
    assert row.passed is None and row.judge_verdict is None and row.transcript is None
    assert row.error == "judge failed: boom"


def test_one_call_cannot_appear_twice_in_a_run(db: Session, settings: Settings) -> None:
    from app.services.runs import record_voice_run_result, start_voice_run

    run = start_voice_run(db, org_id=ORG, call_count=1, trigger="selected", triggered_by=1)
    record_voice_run_result(db, run.id, org_id=ORG, call_id="a", status="errored", error="first")
    record_voice_run_result(db, run.id, org_id=ORG, call_id="a", status="passed")

    rows = db.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run.id)).all()
    assert [(r.status, r.passed, r.error) for r in rows] == [("passed", True, None)]


# ── run completion and totals ────────────────────────────────────────────


def test_a_run_stays_open_until_every_queued_call_is_recorded(db: Session) -> None:
    from app.services.runs import complete_voice_run_if_finished, record_voice_run_result, start_voice_run

    run = start_voice_run(db, org_id=ORG, call_count=3, trigger="selected", triggered_by=1)
    record_voice_run_result(db, run.id, org_id=ORG, call_id="a", status="passed")
    record_voice_run_result(db, run.id, org_id=ORG, call_id="b", status="failed", finding_count=2)
    complete_voice_run_if_finished(db, run.id)
    assert db.get(VoiceEvalRun, run.id).status == "running"  # type: ignore[union-attr]

    record_voice_run_result(db, run.id, org_id=ORG, call_id="c", status="errored", error="x")
    complete_voice_run_if_finished(db, run.id)

    done = db.get(VoiceEvalRun, run.id)
    assert done is not None and done.status == "completed" and done.completed_at is not None
    # Errored calls were covered but never judged, so they count as neither pass nor fail.
    assert (done.passed_calls, done.failed_calls, done.total_calls) == (1, 1, 3)


def test_run_totals_exclude_errored_and_skipped_calls(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    add_call(db, settings, "ok1")
    add_call(db, settings, "ok2")
    add_call(db, settings, "norec", recording=False)

    run_id = client.post("/api/v1/voice-evals/run", json={"call_ids": ["ok1", "ok2", "norec"]}).json()["run_id"]

    run = poll(client, run_id)
    statuses = [r["status"] for r in run["results"]]
    assert statuses.count("errored") == 1
    assert run["total_calls"] == 3 and run["passed_calls"] + run["failed_calls"] == 2
    # Worst first: errored/failed rows lead the drill-down.
    assert statuses[-1] in ("passed", "failed") and statuses[0] in ("failed", "errored")


def test_run_history_lists_newest_first_with_progress_for_open_runs(client: TestClient, db: Session) -> None:
    from app.services.runs import record_voice_run_result, start_voice_run

    first = start_voice_run(db, org_id=ORG, call_count=1, trigger="run-now", triggered_by=1)
    second = start_voice_run(db, org_id=ORG, call_count=4, trigger="selected", triggered_by=None)
    record_voice_run_result(db, second.id, org_id=ORG, call_id="a", status="passed")

    runs = client.get("/api/v1/voice-evals/runs").json()["runs"]

    assert [r["id"] for r in runs] == [second.id, first.id]
    assert runs[0]["done_calls"] == 1 and runs[0]["triggered_by"] is None
    assert runs[1]["triggered_by"] == "Demo User"


def test_unknown_run_is_a_404(client: TestClient) -> None:
    assert client.get("/api/v1/voice-evals/runs/999").status_code == 404


# ── lists, filters, detail, recording ────────────────────────────────────


def seed_mixed(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    add_call(db, settings, "p1")
    add_call(db, settings, "w1", channel="whatsapp")
    add_call(db, settings, "g1", channel="chatsdk")
    client.post("/api/v1/voice-evals/run", json={"call_ids": ["p1", "w1"]})


def test_calls_list_merges_channels_and_carries_verdicts(client: TestClient, db: Session, settings: Settings) -> None:
    seed_mixed(client, db, settings)

    body = client.get("/api/v1/voice-evals/calls").json()

    assert body["total"] == 3 and body["judge_configured"] is True
    assert {r["call_id"]: r["evaluated"] for r in body["data"]} == {"p1": True, "w1": True, "g1": False}
    assert body["summary"]["total"] == 3 and body["summary"]["not_evaluated"] == 1
    assert body["summary"]["evaluated"] == 2


def test_calls_list_filters_by_channel_and_search_but_summary_ignores_result(
    client: TestClient, db: Session, settings: Settings
) -> None:
    seed_mixed(client, db, settings)

    assert [r["call_id"] for r in client.get("/api/v1/voice-evals/calls?channel=whatsapp").json()["data"]] == ["w1"]
    assert [r["call_id"] for r in client.get("/api/v1/voice-evals/calls?channel=chatsdk").json()["data"]] == ["g1"]
    assert [r["call_id"] for r in client.get("/api/v1/voice-evals/calls?search=P1").json()["data"]] == ["p1"]
    unevaluated = client.get("/api/v1/voice-evals/calls?result=unevaluated").json()
    assert [r["call_id"] for r in unevaluated["data"]] == ["g1"]
    assert unevaluated["summary"]["total"] == 3


def test_calls_list_rejects_an_unknown_result_filter(client: TestClient) -> None:
    assert client.get("/api/v1/voice-evals/calls?result=bogus").status_code == 422


def test_evals_list_has_only_evaluated_calls_with_an_id(client: TestClient, db: Session, settings: Settings) -> None:
    seed_mixed(client, db, settings)

    body = client.get("/api/v1/voice-evals/evals").json()

    assert {r["call_id"] for r in body["data"]} == {"p1", "w1"}
    assert all(r["id"] == r["eval_id"] and r["id"] is not None for r in body["data"])


def test_detail_of_an_unevaluated_call_is_empty_and_unknown_call_is_404(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_call(db, settings, "a")

    body = client.get("/api/v1/voice-evals/a").json()

    assert body["call"]["evaluated"] is False and body["transcript"] == []
    assert body["judge_verdict"] == {"pass": None, "errors": []}
    assert client.get("/api/v1/voice-evals/ghost").status_code == 404


def test_recording_is_streamed_for_playback(client: TestClient, db: Session, settings: Settings) -> None:
    add_call(db, settings, "a")
    add_call(db, settings, "norec", recording=False)

    ok = client.get("/api/v1/voice-evals/recordings/a")

    assert ok.status_code == 200 and ok.content == (settings.storage_dir / "a.wav").read_bytes()
    assert client.get("/api/v1/voice-evals/recordings/norec").status_code == 404
    assert client.get("/api/v1/voice-evals/recordings/ghost").status_code == 404


def test_mock_judge_is_deterministic_per_call_id(client: TestClient, db: Session, settings: Settings) -> None:
    add_rule(db)
    for cid in ("det-1", "det-2", "det-3", "det-4", "det-5", "det-6"):
        add_call(db, settings, cid)

    def outcomes() -> dict[str, Any]:
        client.post("/api/v1/voice-evals/run", json={"call_ids": ["det-1", "det-2", "det-3", "det-4", "det-5", "det-6"]})
        return {
            cid: client.get(f"/api/v1/voice-evals/{cid}").json()["judge_verdict"]
            for cid in ("det-1", "det-2", "det-3", "det-4", "det-5", "det-6")
        }

    first, second = outcomes(), outcomes()

    assert first == second
    assert {v["pass"] for v in first.values()} == {True, False}
    for v in first.values():
        assert (len(v["errors"]) == 0) == v["pass"] and len(v["errors"]) <= 3
