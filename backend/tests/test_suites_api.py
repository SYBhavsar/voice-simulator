"""Suites and tags on cases: tags on create/edit, ``GET /suites``, and running or estimating a whole suite."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import SimulationScenario
from tests.conftest import ORG, add_rule

API = "/api/v1/simulations"


def make_case(client: TestClient, key: str, **extra: Any) -> int:
    response = client.post(f"{API}/scenarios", json={
        "key": key, "title": key.title(), "persona": "A caller.", "goal": "Get it done.",
        "user_script": ["Hello."], "expected_tool_calls": [{"name": "book_slot", "arguments": {}}], **extra,
    })
    assert response.status_code == 200, response.text
    case_id: int = response.json()["id"]
    return case_id


def add_promoted(db: Session, key: str, tags: list[str] | None = None) -> int:
    row = SimulationScenario(
        organization_id=ORG, key=key, title=key, persona="p", goal="g", user_script=["Hi."],
        expected_tool_calls=[], forbidden_tool_calls=[], source_call_id=f"call-{key}", tags=tags or [],
        created_at=datetime.now(UTC),
    )
    db.add(row)
    db.commit()
    return row.id


def suites(client: TestClient) -> dict[str, int]:
    body = client.get(f"{API}/suites").json()
    return {s["name"]: s["count"] for s in body["suites"]}


def tags_of(client: TestClient, case_id: int) -> list[str]:
    cases = client.get(f"{API}/scenarios").json()["scenarios"]
    found: list[str] = next(s for s in cases if s["id"] == case_id)["tags"]
    return found


# ── tags ─────────────────────────────────────────────────────────────────


def test_tags_are_kept_in_order_and_returned(client: TestClient) -> None:
    case_id = make_case(client, "refund", tags=["smoke", "billing"])

    assert tags_of(client, case_id) == ["smoke", "billing"]


def test_a_case_without_tags_has_an_empty_list(client: TestClient) -> None:
    assert tags_of(client, make_case(client, "plain")) == []


def test_patch_replaces_the_tags_and_leaves_other_fields(client: TestClient) -> None:
    case_id = make_case(client, "refund", tags=["smoke"], character="marcus")

    response = client.patch(f"{API}/scenarios/{case_id}", json={"tags": ["regression", "billing"]})

    assert response.status_code == 200
    assert response.json()["tags"] == ["regression", "billing"]
    assert response.json()["character"] == "marcus"
    client.patch(f"{API}/scenarios/{case_id}", json={"character": "dev"})
    assert tags_of(client, case_id) == ["regression", "billing"]


def test_patch_can_clear_the_tags(client: TestClient) -> None:
    case_id = make_case(client, "refund", tags=["smoke"])

    assert client.patch(f"{API}/scenarios/{case_id}", json={"tags": []}).status_code == 200
    assert tags_of(client, case_id) == []


@pytest.mark.parametrize("bad", [
    ["Smoke"], ["has space"], ["1st"], [""], ["a" * 33], ["smoke", "smoke"], [f"t{i}" for i in range(9)],
])
def test_bad_tags_are_rejected(client: TestClient, bad: list[str]) -> None:
    case_id = make_case(client, "refund")

    assert client.patch(f"{API}/scenarios/{case_id}", json={"tags": bad}).status_code == 422
    create = client.post(f"{API}/scenarios", json={
        "key": "other", "title": "O", "persona": "p", "goal": "g", "user_script": ["x"],
        "expected_tool_calls": [{"name": "book_slot", "arguments": {}}], "tags": bad,
    })
    assert create.status_code == 422


# ── suites ───────────────────────────────────────────────────────────────


def test_the_four_built_in_suites_are_always_listed(client: TestClient) -> None:
    assert suites(client) == {"smoke": 0, "regression": 0, "adversarial": 0, "promoted": 0}


def test_suites_count_cases_by_tag_and_list_other_tags_in_use(client: TestClient) -> None:
    make_case(client, "case_a", tags=["smoke", "billing"])
    make_case(client, "case_b", tags=["smoke", "regression"])
    make_case(client, "case_c", tags=["billing"])

    assert suites(client) == {"smoke": 2, "regression": 1, "adversarial": 0, "promoted": 0, "billing": 2}


def test_adversarial_and_promoted_cases_belong_without_a_stored_tag(client: TestClient, db: Session) -> None:
    make_case(client, "attack", adversarial=True)
    add_promoted(db, "from_call")
    add_promoted(db, "tagged_too", tags=["promoted", "smoke"])

    counts = suites(client)

    assert counts["adversarial"] == 1
    assert counts["promoted"] == 2  # a stored 'promoted' tag does not count twice
    assert counts["smoke"] == 1


# ── running a suite ──────────────────────────────────────────────────────


def start(client: TestClient, **body: Any) -> Any:
    return client.post(f"{API}/runs", json={"agent_version": "build-a", "trials": 2, **body})


def test_a_run_over_a_suite_plays_only_its_cases(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    make_case(client, "case_a", tags=["smoke"])
    make_case(client, "case_b", tags=["smoke"])
    make_case(client, "case_c", tags=["regression"])

    response = start(client, suite="smoke")

    assert response.status_code == 200, response.text
    assert response.json()["call_count"] == 4


def test_the_adversarial_suite_runs_flagged_cases(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    make_case(client, "attack", adversarial=True)
    make_case(client, "calm")

    assert start(client, suite="adversarial").json()["call_count"] == 2


def test_the_promoted_suite_runs_promoted_cases(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    add_promoted(db, "from_call")
    make_case(client, "calm")

    assert start(client, suite="promoted").json()["call_count"] == 2


def test_a_quarantined_case_stays_in_its_suite(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    case_id = make_case(client, "flaky", tags=["smoke"])
    client.post(f"{API}/scenarios/{case_id}/quarantine", json={"quarantined": True})

    assert suites(client)["smoke"] == 1
    assert start(client, suite="smoke").json()["call_count"] == 2


def test_a_suite_cannot_be_combined_with_scenario_ids(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    case_id = make_case(client, "case_a", tags=["smoke"])

    assert start(client, suite="smoke", scenario_ids=[case_id]).status_code == 422


@pytest.mark.parametrize("name", ["nonexistent", "regression"])
def test_an_unknown_or_empty_suite_is_rejected(client: TestClient, db: Session, name: str) -> None:
    add_rule(db, provider="mock")
    make_case(client, "case_a", tags=["smoke"])

    assert start(client, suite=name).status_code == 422


def test_estimate_accepts_a_suite(client: TestClient) -> None:
    make_case(client, "case_a", tags=["smoke"])
    make_case(client, "case_b", tags=["smoke"])
    make_case(client, "case_c")

    body = client.get(f"{API}/estimate", params={"suite": "smoke", "trials": 3}).json()

    assert body["calls"] == 6


def test_estimate_rejects_a_suite_with_ids_or_an_unknown_suite(client: TestClient) -> None:
    case_id = make_case(client, "case_a", tags=["smoke"])

    assert client.get(f"{API}/estimate", params={"suite": "smoke", "scenario_ids": [case_id]}).status_code == 422
    assert client.get(f"{API}/estimate", params={"suite": "nope"}).status_code == 422
