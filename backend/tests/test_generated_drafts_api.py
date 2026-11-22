"""Generated draft cases: ``POST /drafts/generate``, reviewing them, and keeping or discarding each one."""

from __future__ import annotations

import re
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from tests.conftest import add_rule

API = "/api/v1/simulations"
PROMPT = (
    "You are Castro, the support agent for Graas Retail. "
    "Refunds above 150 need a supervisor. Never read a card number back to the caller. "
    "Quote prices only from the plan list. Transfer to a person within two turns when asked."
)
KEY = re.compile(r"^[a-z][a-z0-9_]{1,62}$")


def generate(client: TestClient, **body: Any) -> Any:
    return client.post(f"{API}/drafts/generate", json={"source": "prompt", "text": PROMPT, **body})


def drafts(client: TestClient) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = client.get(f"{API}/drafts").json()["drafts"]
    return found


def cases(client: TestClient) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = client.get(f"{API}/scenarios").json()["scenarios"]
    return found


# ── generating ───────────────────────────────────────────────────────────


def test_generate_returns_drafts_that_are_not_cases_yet(client: TestClient) -> None:
    before = len(cases(client))
    response = generate(client, count=3)
    assert response.status_code == 200, response.text
    made = response.json()["drafts"]
    assert len(made) == 3
    assert len(cases(client)) == before
    assert [d["id"] for d in drafts(client)] == [d["id"] for d in made]


def test_a_draft_has_a_script_an_origin_no_tool_expectations_and_valid_fields(client: TestClient) -> None:
    for draft in generate(client, count=4).json()["drafts"]:
        assert KEY.match(draft["key"])
        assert draft["title"] and draft["persona"] and draft["goal"]
        assert 2 <= len(draft["user_script"]) <= 3
        assert draft["expected_tool_calls"] == [] and draft["forbidden_tool_calls"] == []
        assert "generated" in draft["tags"]
        assert draft["origin"].startswith("From the agent prompt: ")
        assert draft["source_call_id"] is None


def test_the_origin_names_the_source(client: TestClient) -> None:
    kb = generate(client, source="knowledge", text="Appointments can be moved free of charge up to 24 hours before.")
    assert kb.json()["drafts"][0]["origin"].startswith("From the knowledge base: ")
    free = generate(client, source="description", text="Callers disputing a charge on a noisy line.")
    assert free.json()["drafts"][0]["origin"].startswith("From a description: ")


def test_generation_is_deterministic_apart_from_keys_and_ids(client: TestClient) -> None:
    def shape(draft: dict[str, Any]) -> tuple[Any, ...]:
        return (draft["title"], draft["user_script"], draft["character"], draft["conditions"], draft["persona"])

    first = [shape(d) for d in generate(client, count=3).json()["drafts"]]
    second = generate(client, count=3).json()["drafts"]
    assert first == [shape(d) for d in second]
    assert len({d["key"] for d in drafts(client)}) == 6  # keys stay unique


def test_vary_spreads_characters_and_keeps_conditions_mostly_mild(client: TestClient) -> None:
    made = generate(client, count=4, vary=True).json()["drafts"]
    characters = {d["character"] for d in made}
    assert len(characters) >= 3 and "orig" not in characters
    for d in made:
        levels = [d["conditions"][name] for name in ("noise", "second_speaker", "codec", "latency", "jitter")]
        assert all(0 <= level <= 3 for level in levels)


def test_without_vary_every_draft_uses_the_default_character_and_a_clean_line(client: TestClient) -> None:
    for d in generate(client, count=4, vary=False).json()["drafts"]:
        assert d["character"] == "priya"
        assert d["conditions"] == {
            "noise": 0, "second_speaker": 0, "codec": 0, "latency": 0, "jitter": 0, "behaviors": [], "ambient": None, "both_ways": False, "accent": None,
        }


def test_count_is_capped_by_the_sentences_available(client: TestClient) -> None:
    made = generate(client, source="description", text="Callers who ask for a refund twice.", count=8).json()["drafts"]
    assert len(made) == 1


@pytest.mark.parametrize("text", ["", "   \n  ", "ok", "!!! ..."])
def test_text_without_a_usable_sentence_is_rejected(client: TestClient, text: str) -> None:
    assert generate(client, text=text).status_code == 422
    assert drafts(client) == []


@pytest.mark.parametrize("body", [{"count": 0}, {"count": 9}, {"source": "magic"}, {"text": "x" * 8001}])
def test_invalid_requests_are_rejected(client: TestClient, body: dict[str, Any]) -> None:
    assert generate(client, **body).status_code == 422


def test_an_unknown_generator_provider_is_a_clear_error(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GENERATOR_PROVIDER", "nope")
    from app.config import get_settings

    get_settings.cache_clear()
    response = generate(client)
    assert response.status_code == 422
    assert "nope" in response.json()["detail"] and "mock" in response.json()["detail"]


# ── drafts stay out of everything that counts cases ──────────────────────


def make_case(client: TestClient, key: str) -> int:
    response = client.post(f"{API}/scenarios", json={
        "key": key, "title": key, "persona": "A caller.", "goal": "Get it done.",
        "user_script": ["Hello."], "expected_tool_calls": [{"name": "book_slot", "arguments": {}}],
    })
    assert response.status_code == 200, response.text
    case_id: int = response.json()["id"]
    return case_id


def test_drafts_are_not_counted_in_suites_estimates_or_runs(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    make_case(client, "real_case")
    generate(client, count=4)
    suites = {s["name"]: s["count"] for s in client.get(f"{API}/suites").json()["suites"]}
    assert suites["adversarial"] == 0 and suites.get("generated", 0) == 0
    assert client.get(f"{API}/suites").json()["suites"][0]["count"] == 0
    assert client.get(f"{API}/estimate", params={"trials": 2}).json()["calls"] == 2
    run = client.post(f"{API}/runs", json={"agent_version": "b1", "trials": 2})
    assert run.status_code == 200, run.text
    assert run.json()["call_count"] == 2


def test_a_draft_cannot_be_edited_quarantined_or_deleted_as_a_case(client: TestClient) -> None:
    draft_id = generate(client, count=1).json()["drafts"][0]["id"]
    assert client.patch(f"{API}/scenarios/{draft_id}", json={"tags": ["x"]}).status_code == 404
    assert client.post(f"{API}/scenarios/{draft_id}/quarantine", json={"quarantined": True}).status_code == 404
    assert client.delete(f"{API}/scenarios/{draft_id}").status_code == 404
    assert len(drafts(client)) == 1


# ── keeping and discarding ───────────────────────────────────────────────


def test_approving_a_draft_makes_it_a_normal_case(client: TestClient) -> None:
    draft = generate(client, count=1).json()["drafts"][0]
    response = client.post(f"{API}/drafts/{draft['id']}/approve")
    assert response.status_code == 200, response.text
    assert response.json()["id"] == draft["id"]
    assert drafts(client) == []
    assert draft["id"] in [c["id"] for c in cases(client)]
    edited = client.patch(f"{API}/scenarios/{draft['id']}", json={"tags": ["generated", "smoke"]})
    assert edited.status_code == 200
    suites = {s["name"]: s["count"] for s in client.get(f"{API}/suites").json()["suites"]}
    assert suites["smoke"] >= 1 and suites["generated"] == 1


def test_an_approved_case_is_counted_and_runs(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    draft_id = generate(client, count=1).json()["drafts"][0]["id"]
    before = client.get(f"{API}/estimate", params={"trials": 1}).json()["calls"]
    client.post(f"{API}/drafts/{draft_id}/approve")
    assert client.get(f"{API}/estimate", params={"trials": 1}).json()["calls"] == before + 1
    run = client.post(f"{API}/runs", json={"agent_version": "b1", "trials": 1, "scenario_ids": [draft_id]})
    assert run.status_code == 200, run.text
    assert run.json()["call_count"] == 1


def test_approving_twice_or_an_unknown_id_is_404(client: TestClient) -> None:
    draft_id = generate(client, count=1).json()["drafts"][0]["id"]
    assert client.post(f"{API}/drafts/{draft_id}/approve").status_code == 200
    assert client.post(f"{API}/drafts/{draft_id}/approve").status_code == 404
    assert client.post(f"{API}/drafts/99999/approve").status_code == 404


def test_approving_several_is_all_or_nothing(client: TestClient) -> None:
    ids = [d["id"] for d in generate(client, count=3).json()["drafts"]]
    bad = client.post(f"{API}/drafts/approve", json={"ids": [ids[0], 99999]})
    assert bad.status_code == 404
    assert len(drafts(client)) == 3
    ok = client.post(f"{API}/drafts/approve", json={"ids": ids})
    assert ok.status_code == 200
    assert [s["id"] for s in ok.json()["scenarios"]] == ids
    assert drafts(client) == []


def test_approving_an_active_case_through_the_drafts_route_is_rejected(client: TestClient) -> None:
    active = make_case(client, "real_case")
    assert client.post(f"{API}/drafts/{active}/approve").status_code == 404
    assert client.post(f"{API}/drafts/approve", json={"ids": [active]}).status_code == 404


def test_approve_ids_must_be_a_non_empty_list(client: TestClient) -> None:
    assert client.post(f"{API}/drafts/approve", json={"ids": []}).status_code == 422


def test_discarding_deletes_only_drafts(client: TestClient) -> None:
    ids = [d["id"] for d in generate(client, count=2).json()["drafts"]]
    assert client.delete(f"{API}/drafts/{ids[0]}").status_code == 200
    assert [d["id"] for d in drafts(client)] == [ids[1]]
    client.post(f"{API}/drafts/{ids[1]}/approve")
    assert client.delete(f"{API}/drafts/{ids[1]}").status_code == 404
    assert ids[1] in [c["id"] for c in cases(client)]
    assert client.delete(f"{API}/drafts/99999").status_code == 404
