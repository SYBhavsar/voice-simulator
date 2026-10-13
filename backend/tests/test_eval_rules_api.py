from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import add_rule

BASE = "/api/v1/conversation-evals/rules"
PAYLOAD = {"name": "my-judge", "rule_type": "voice_judge", "definition": {"agent": {"prompt": "Be strict."}}}


def test_seed_defaults_is_idempotent(client: TestClient, db: Session) -> None:
    assert client.post(f"{BASE}/seed-defaults").json() == {"created": 1, "skipped": 0}
    assert client.post(f"{BASE}/seed-defaults").json() == {"created": 0, "skipped": 1}

    rules = client.get(BASE).json()["rules"]
    assert [r["name"] for r in rules] == ["voice-quality-judge"]
    assert rules[0]["creator"] == {"name": "Demo User"}


def test_create_update_toggle_and_delete_a_rule(client: TestClient, db: Session) -> None:
    created = client.post(BASE, json=PAYLOAD).json()
    assert created["status"] == "active" and created["definition"]["agent"]["prompt"] == "Be strict."

    updated = client.put(f"{BASE}/{created['id']}", json={**PAYLOAD, "name": "renamed"}).json()
    assert updated["name"] == "renamed"

    assert client.post(f"{BASE}/{created['id']}/toggle").json()["status"] == "inactive"
    assert client.post(f"{BASE}/{created['id']}/toggle").json()["status"] == "active"

    assert client.delete(f"{BASE}/{created['id']}").json() == {"message": "Rule deleted"}
    assert client.get(BASE).json()["rules"] == []


def test_only_audio_capable_providers_are_accepted(client: TestClient) -> None:
    ok = {**PAYLOAD, "definition": {"agent": {"provider": "openai"}}}
    bad = {**PAYLOAD, "definition": {"agent": {"provider": "anthropic"}}}

    assert client.post(BASE, json=ok).status_code == 200
    assert client.post(BASE, json=bad).status_code == 422
    assert client.post(BASE, json={**PAYLOAD, "rule_type": "llm_judge"}).status_code == 422


def test_unknown_rule_is_a_404(client: TestClient) -> None:
    assert client.put(f"{BASE}/99", json=PAYLOAD).status_code == 404
    assert client.post(f"{BASE}/99/toggle").status_code == 404
    assert client.delete(f"{BASE}/99").status_code == 404


def test_a_deactivated_judge_blocks_runs(client: TestClient, db: Session) -> None:
    add_rule(db, status="inactive")

    response = client.post("/api/v1/voice-evals/run", json={"call_ids": ["a"]})

    assert response.status_code == 422
