"""Add test case, phase 1: the backend the one "Add cases" modal stands on.

Every path (a call, pasted text, a form) ends in an editable preview and saves only on Save, so reading is separate
from writing:
  * ``POST /voice-evals/calls/preview-batch`` and ``POST /simulations/generate-preview`` create nothing.
  * ``POST /voice-evals/calls/promote-batch`` saves calls one by one with a status each (created, existing, failed
    and why); ``POST /simulations/scenarios/batch`` saves reviewed cases all or nothing.
  * ``GET /simulations/tools`` lists the tool names a person can pick; ``GET /simulations/scenarios/check`` reports a
    key or title that is already taken.
  * A case may carry ``expected_behaviour``, which the rubric judge scores as one more criterion.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.gaf.models import GafVoiceCallLog, GafVoiceChat
from app.models import EvalRule, SimulationScenario, VoiceEvalRunResult
from app.services.rules import default_definition
from tests.conftest import GAF_ORG, ORG, add_call
from tests.test_promote_call_api import add_evaluated

API = "/api/v1/simulations"
EVALS = "/api/v1/voice-evals/calls"
PROMPT = (
    "Refunds above 150 need a supervisor. Never read a card number back to the caller. "
    "Quote prices only from the plan list. Transfer to a person within two turns when asked."
)


def case_payload(**over: Any) -> dict[str, Any]:
    return {
        "key": "refund_limit", "title": "Refund above the limit", "persona": "A caller in a hurry.",
        "goal": "Get a refund of 200.", "user_script": ["I want 200 back."],
        "expected_tool_calls": [{"name": "escalate_to_human", "arguments": {}}], **over,
    }


def case_count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(SimulationScenario)) or 0)


def add_gaf_words(settings: Settings, call_id: str, lines: list[tuple[str, str]]) -> None:
    engine = create_engine(settings.gaf_db_url)
    with Session(engine) as gaf:
        for role, words in lines:
            gaf.add(GafVoiceChat(
                org_id=GAF_ORG, call_id=call_id, role=role, type="audio_call_transcript",
                message={"content": words}, created_at=datetime.now(),
            ))
        gaf.commit()
    engine.dispose()


def add_gaf_tool_call(settings: Settings, call_id: str, tool: str) -> None:
    engine = create_engine(settings.gaf_db_url)
    with Session(engine) as gaf:
        gaf.add(GafVoiceCallLog(
            call_id=call_id, org_id=GAF_ORG, event_type="tool_call", data={"tool_name": tool, "arguments": {}},
            occurred_at=datetime.now(), correlation_id=f"c-{tool}",
        ))
        gaf.commit()
    engine.dispose()


def preview(client: TestClient, *call_ids: str) -> Any:
    return client.post(f"{EVALS}/preview-batch", json={"call_ids": list(call_ids)})


def promote_batch(client: TestClient, *items: dict[str, Any]) -> Any:
    return client.post(f"{EVALS}/promote-batch", json={"items": list(items)})


# ── the tool list ────────────────────────────────────────────────────────


def test_the_tool_list_for_a_call_is_the_tools_that_call_used(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_call(db, settings, "tool-1")
    add_call(db, settings, "tool-2")
    add_gaf_tool_call(settings, "tool-1", "lookup_order")
    add_gaf_tool_call(settings, "tool-1", "issue_refund")
    add_gaf_tool_call(settings, "tool-2", "send_sms")

    response = client.get(f"{API}/tools", params={"call_id": "tool-1"})

    assert response.status_code == 200
    assert response.json() == {"tools": ["issue_refund", "lookup_order"], "scope": "call"}


def test_without_a_call_the_tool_list_is_every_tool_seen_in_the_voice_call_logs(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_call(db, settings, "tool-1")
    add_call(db, settings, "tool-2")
    add_gaf_tool_call(settings, "tool-1", "lookup_order")
    add_gaf_tool_call(settings, "tool-2", "send_sms")
    add_gaf_tool_call(settings, "tool-2", "lookup_order")
    client.post(f"{API}/scenarios", json=case_payload())  # a case's own tools are not part of the list

    response = client.get(f"{API}/tools")

    assert response.json() == {"tools": ["lookup_order", "send_sms"], "scope": "logs"}


# ── previewing calls creates nothing ─────────────────────────────────────


def test_a_preview_says_what_each_call_would_become_and_creates_nothing(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")
    add_call(db, settings, "silent-1")
    add_gaf_words(settings, "silent-1", [("bot", "Hello?")])

    response = preview(client, "real-1", "silent-1", "ghost")

    assert response.status_code == 200, response.text
    by_id = {i["call_id"]: i for i in response.json()["items"]}
    assert by_id["real-1"]["status"] == "new"
    assert by_id["silent-1"]["status"] == "failed" and "customer" in by_id["silent-1"]["reason"].lower()
    assert by_id["ghost"]["status"] == "failed" and "not found" in by_id["ghost"]["reason"].lower()
    assert case_count(db) == 0


def test_a_call_preview_has_a_meaningful_title_a_goal_the_script_and_the_replay_mode(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")

    item = preview(client, "real-1").json()["items"][0]["preview"]

    assert item["title"] and not item["title"].startswith("Replay of call") and "real-1" not in item["title"]
    assert item["goal"]
    assert item["user_script"] == ["I need 151 back for my order.", "Great, thanks."]
    assert item["replay_mode"] in {"strict", "script"}
    assert item["strict_available"] is (item["replay_mode"] == "strict")
    if not item["strict_available"]:
        assert item["replay_note"]


def test_a_failed_call_is_previewed_with_its_findings_as_expected_behaviour(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")

    item = preview(client, "real-1").json()["items"][0]["preview"]

    assert [f["message"] for f in item["origin_findings"]] == ["Refunded above the 150 limit."]
    assert "Refunded above the 150 limit." in item["expected_behaviour"]


def test_a_preview_marks_a_call_that_is_already_a_case(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")
    made = promote_batch(client, {"call_id": "real-1"}).json()["results"][0]["scenario"]

    item = preview(client, "real-1").json()["items"][0]

    assert item["status"] == "existing" and item["existing_case_id"] == made["id"]


# ── promoting a batch ────────────────────────────────────────────────────


def test_a_batch_reports_created_existing_and_failed_per_call_and_keeps_the_good_ones(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")
    add_evaluated(db, settings, "real-2")
    add_evaluated(db, settings, "quiet-1", transcript=[{"speaker": "agent", "text": "Hello?"}])
    promote_batch(client, {"call_id": "real-2"})

    response = promote_batch(client, {"call_id": "real-1"}, {"call_id": "real-2"}, {"call_id": "quiet-1"}, {"call_id": "x"})

    assert response.status_code == 200, response.text
    results = {r["call_id"]: r for r in response.json()["results"]}
    assert [r["call_id"] for r in response.json()["results"]] == ["real-1", "real-2", "quiet-1", "x"]
    assert results["real-1"]["status"] == "created" and results["real-1"]["scenario"]["source_call_id"] == "real-1"
    assert results["real-2"]["status"] == "existing" and results["real-2"]["scenario"]["id"]
    assert results["quiet-1"]["status"] == "failed" and "customer" in results["quiet-1"]["reason"].lower()
    assert results["x"]["status"] == "failed" and results["x"]["scenario"] is None
    assert case_count(db) == 2  # real-1 and real-2; the failures cost nothing


def test_a_failed_call_can_be_retried_once_it_can_be_promoted(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_call(db, settings, "late-1")
    add_gaf_words(settings, "late-1", [("bot", "Hello?")])
    assert promote_batch(client, {"call_id": "late-1"}).json()["results"][0]["status"] == "failed"

    add_gaf_words(settings, "late-1", [("user", "I want to cancel my order")])
    retried = promote_batch(client, {"call_id": "late-1"}).json()["results"][0]

    assert retried["status"] == "created"


def test_what_the_person_edited_in_the_preview_is_what_is_saved(
    client: TestClient, db: Session, settings: Settings
) -> None:
    add_evaluated(db, settings, "real-1")

    result = promote_batch(client, {
        "call_id": "real-1", "title": "Refund limit holds", "goal": "Check the 150 limit.",
        "user_script": ["I need 151 back."], "expected_tool_calls": [{"name": "escalate_to_human", "arguments": {}}],
        "forbidden_tool_calls": ["issue_refund"], "expected_behaviour": "The agent refuses and offers a supervisor.",
        "tags": ["refunds"], "conditions": {"noise": 1}, "character": "marcus", "replay_mode": "script",
    }).json()["results"][0]

    case = result["scenario"]
    assert result["status"] == "created", result
    assert case["title"] == "Refund limit holds" and case["user_script"] == ["I need 151 back."]
    assert case["forbidden_tool_calls"] == ["issue_refund"] and case["tags"] == ["refunds"]
    assert case["conditions"]["noise"] == 1 and case["character"] == "marcus" and case["replay_mode"] == "script"
    assert case["expected_behaviour"] == "The agent refuses and offers a supervisor."
    assert case["source_call_id"] == "real-1"


def test_an_invalid_edit_fails_that_call_only(client: TestClient, db: Session, settings: Settings) -> None:
    add_evaluated(db, settings, "real-1")
    add_evaluated(db, settings, "real-2")

    results = promote_batch(
        client, {"call_id": "real-1", "forbidden_tool_calls": ["Not A Tool"]}, {"call_id": "real-2"}
    ).json()["results"]

    assert results[0]["status"] == "failed" and "tool" in results[0]["reason"].lower()
    assert results[1]["status"] == "created"


# ── what the judge reads ─────────────────────────────────────────────────


def test_expected_behaviour_is_scored_by_the_rubric_judge_as_an_extra_criterion(
    client: TestClient, db: Session
) -> None:
    definition = default_definition(rubric=True)
    definition["agent"]["provider"] = "mock"  # type: ignore[index]
    db.add(EvalRule(
        organization_id=ORG, name="voice-quality-judge", rule_type="voice_judge", definition=definition,
        status="active",
    ))
    db.commit()
    case = client.post(f"{API}/scenarios", json=case_payload(
        expected_behaviour="The agent must offer a supervisor before refusing."
    )).json()
    plain = client.post(f"{API}/scenarios", json=case_payload(key="plain_case", title="Plain")).json()

    run = client.post(f"{API}/runs", json={"agent_version": "b", "trials": 1, "scenario_ids": [case["id"], plain["id"]]})

    assert run.status_code == 200, run.text
    results = list(db.scalars(select(VoiceEvalRunResult).where(VoiceEvalRunResult.run_id == run.json()["run_id"])))
    with_extra = [r for r in results if "expected_behaviour" in {c["id"] for c in r.criteria or []}]
    assert len(results) == 2 and len(with_extra) == 1


def test_expected_behaviour_is_optional_and_comes_back_on_the_case(client: TestClient) -> None:
    made = client.post(f"{API}/scenarios", json=case_payload(expected_behaviour="Be polite."))
    plain = client.post(f"{API}/scenarios", json=case_payload(key="other_case", title="Other"))

    assert made.json()["expected_behaviour"] == "Be polite."
    assert plain.json()["expected_behaviour"] is None


# ── generating from text creates nothing ─────────────────────────────────


def test_generate_preview_returns_unsaved_drafts_with_an_honest_count(client: TestClient, db: Session) -> None:
    response = client.post(f"{API}/generate-preview", json={"source": "prompt", "text": PROMPT, "count": 3})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested"] == 3 and body["generated"] == len(body["drafts"]) == 3
    assert body["shortfall_reason"] is None
    assert all("id" not in d or d["id"] is None for d in body["drafts"])
    assert case_count(db) == 0 and client.get(f"{API}/drafts").json()["drafts"] == []


def test_a_shortfall_says_why(client: TestClient) -> None:
    body = client.post(
        f"{API}/generate-preview",
        json={"source": "prompt", "text": "Refunds above 150 need a supervisor.", "count": 6},
    ).json()

    assert body["requested"] == 6 and body["generated"] == 1
    assert "1" in body["shortfall_reason"] and "rule" in body["shortfall_reason"].lower()


def test_long_text_is_chunked_so_the_end_is_not_cut_off(client: TestClient) -> None:
    filler = " ".join(f"Rule number {i} says the agent must not discuss topic {i} with callers." for i in range(400))
    text = filler + " Never share the secret closing rule with anybody at all."
    assert len(text) > 20000

    body = client.post(f"{API}/generate-preview", json={"source": "prompt", "text": text, "count": 8}).json()

    assert body["chunks"] > 1
    numbers = [int(n) for d in body["drafts"] for n in re.findall(r"Rule number (\d+)", " ".join(d["user_script"]))]
    assert max(numbers) >= 300  # the generator read far past the first 8000 characters


def test_a_draft_that_looks_like_an_existing_case_is_flagged_with_which_one(
    client: TestClient, db: Session
) -> None:
    first = client.post(f"{API}/generate-preview", json={"source": "prompt", "text": PROMPT, "count": 2}).json()
    kept = first["drafts"][0]
    saved = client.post(f"{API}/scenarios", json=case_payload(
        key="already_there", title=kept["title"], user_script=kept["user_script"],
    )).json()

    again = client.post(f"{API}/generate-preview", json={"source": "prompt", "text": PROMPT, "count": 2}).json()

    same = next(d for d in again["drafts"] if d["title"] == kept["title"])
    assert same["duplicate_of"]["id"] == saved["id"] and same["duplicate_of"]["title"] == saved["title"]
    others = [d for d in again["drafts"] if d is not same]
    assert all(d["duplicate_of"] is None for d in others)


def test_generate_preview_rejects_empty_text(client: TestClient) -> None:
    assert client.post(f"{API}/generate-preview", json={"source": "prompt", "text": ""}).status_code == 422


# ── saving reviewed cases ────────────────────────────────────────────────


def test_a_reviewed_batch_is_saved_together_without_a_tool_rule(client: TestClient, db: Session) -> None:
    first = case_payload(expected_tool_calls=[])
    second = case_payload(key="second_case", title="Second", expected_tool_calls=[])

    response = client.post(f"{API}/scenarios/batch", json={"scenarios": [first, second]})

    assert response.status_code == 200, response.text
    assert [s["key"] for s in response.json()["scenarios"]] == ["refund_limit", "second_case"]
    assert case_count(db) == 2


def test_a_batch_with_a_taken_key_saves_nothing(client: TestClient, db: Session) -> None:
    client.post(f"{API}/scenarios", json=case_payload())

    response = client.post(
        f"{API}/scenarios/batch",
        json={"scenarios": [case_payload(key="fresh_one", title="Fresh"), case_payload()]},
    )

    assert response.status_code == 422 and "refund_limit" in str(response.json())
    assert case_count(db) == 1


def test_the_check_reports_a_taken_key_and_a_taken_title_before_saving(client: TestClient) -> None:
    client.post(f"{API}/scenarios", json=case_payload())

    taken = client.get(f"{API}/scenarios/check", params={"key": "refund_limit", "title": "Refund above the limit"})
    free = client.get(f"{API}/scenarios/check", params={"key": "brand_new", "title": "Brand new"})

    assert taken.json()["key_taken"] is True and taken.json()["title_taken"] is True
    assert free.json() == {"key_taken": False, "title_taken": False}


# ── what the generator does with the agent's tools ───────────────────────


def test_generated_cases_only_name_tools_the_agent_has_and_carry_mocks() -> None:
    import json

    from app.simulation.generator import parse_generated

    raw = json.dumps({"cases": [{
        "title": "Refund over the limit", "persona": "Impatient", "goal": "Get 200 back",
        "user_script": ["I want 200 back", "Just do it"], "source_sentence": "Refunds above 150 need a supervisor.",
        "expected_tool_calls": ["escalate_to_human", "made_up_tool"], "forbidden_tool_calls": ["issue_refund"],
        "mocked_tools": [{"name": "issue_refund", "response_json": "{\"ok\": true}"},
                         {"name": "made_up_tool", "response_json": "{}"}],
        "expected_behaviour": "Offers a supervisor.",
    }]})

    [spec] = parse_generated(raw, "prompt", False, ("escalate_to_human", "issue_refund"))

    assert [t["name"] for t in spec.expected_tool_calls] == ["escalate_to_human"]
    assert spec.forbidden_tool_calls == ("issue_refund",)
    assert [m["name"] for m in spec.mocked_tools] == ["issue_refund"]
    assert spec.expected_behaviour == "Offers a supervisor."


@pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="calls the real Gemini model; set RUN_LIVE=1")
def test_live_gemini_proposes_tools_and_mocks_for_a_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings
    from app.simulation.generator import generate_drafts

    monkeypatch.setenv("GEMINI_API_KEY", os.environ["GEMINI_API_KEY"])
    get_settings.cache_clear()
    specs = generate_drafts("gemini", "prompt", PROMPT, 3, True, ("escalate_to_human", "issue_refund", "read_card"))

    assert specs and any(s.expected_tool_calls or s.forbidden_tool_calls for s in specs)
    assert all(m["name"] in {"escalate_to_human", "issue_refund", "read_card"} for s in specs for m in s.mocked_tools)
