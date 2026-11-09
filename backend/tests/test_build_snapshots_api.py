"""Step 4 of test automation: a build label can pin a snapshot of what it is (prompt, model, settings), every
run keeps a copy of the snapshot as it was when the run started, and the build comparison shows what changed.
Integration tests against the real API.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import add_rule
from tests.test_build_comparison_api import API, compare, make_scenario


def pin(client: TestClient, version: str, **body: Any) -> Any:
    return client.put(f"{API}/builds/{version}", json={"prompt": "You are a helpful agent.", **body})


def start(client: TestClient, version: str, scenario_id: int) -> int:
    response = client.post(f"{API}/runs", json={"agent_version": version, "trials": 1, "scenario_ids": [scenario_id]})
    assert response.status_code == 200, response.text
    run_id: int = response.json()["run_id"]
    return run_id


def two_runs(client: TestClient, db: Session, base: dict[str, Any] | None, cand: dict[str, Any] | None) -> Any:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, "refund")
    ids = []
    for version, snapshot in (("v1", base), ("v2", cand)):
        if snapshot is not None:
            assert pin(client, version, **snapshot).status_code == 200
        ids.append(start(client, version, scenario_id))
    response = compare(client, ids[0], ids[1])
    assert response.status_code == 200, response.text
    return response.json()["changes"]


# ── the snapshot of a build ──────────────────────────────────────────────


def test_pinning_a_build_stores_its_prompt_model_and_settings(client: TestClient) -> None:
    response = pin(client, "v42", model="fable-5-1", settings={"temperature": 0.2, "tools_enabled": True})

    assert response.status_code == 200
    body = client.get(f"{API}/builds/v42").json()
    assert body["version"] == "v42"
    assert body["snapshot"]["prompt"] == "You are a helpful agent."
    assert body["snapshot"]["model"] == "fable-5-1"
    assert body["snapshot"]["settings"] == {"temperature": 0.2, "tools_enabled": True}
    assert body["run_count"] == 0


def test_pinning_again_replaces_the_snapshot(client: TestClient) -> None:
    pin(client, "v42", model="a", settings={"temperature": 0.4})

    pin(client, "v42", prompt="New prompt.")

    snapshot = client.get(f"{API}/builds/v42").json()["snapshot"]
    assert (snapshot["prompt"], snapshot["model"], snapshot["settings"]) == ("New prompt.", None, {})


def test_an_unknown_build_is_not_found(client: TestClient) -> None:
    assert client.get(f"{API}/builds/nope").status_code == 404


def test_a_snapshot_that_breaks_the_rules_is_refused(client: TestClient) -> None:
    too_many = {f"key_{i}": i for i in range(21)}
    bad = [
        {"prompt": "x" * 20001},
        {"prompt": ""},
        {"prompt": "ok", "settings": {"Temperature": 1}},
        {"prompt": "ok", "settings": {"nested": {"a": 1}}},
        {"prompt": "ok", "settings": {"list": [1]}},
        {"prompt": "ok", "settings": too_many},
    ]
    for body in bad:
        assert client.put(f"{API}/builds/v1", json=body).status_code == 422, body
    assert client.put(f"{API}/builds/{'a' * 65}", json={"prompt": "ok"}).status_code == 422


def test_builds_lists_pinned_labels_and_labels_that_only_have_runs(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, "refund")
    pin(client, "pinned-only")
    pin(client, "both")
    start(client, "both", scenario_id)
    start(client, "both", scenario_id)
    start(client, "runs-only", scenario_id)

    rows = {b["version"]: b for b in client.get(f"{API}/builds").json()["builds"]}

    assert set(rows) == {"pinned-only", "both", "runs-only"}
    assert rows["pinned-only"]["run_count"] == 0 and rows["pinned-only"]["snapshot"] is not None
    assert rows["both"]["run_count"] == 2 and rows["both"]["snapshot"] is not None
    assert rows["runs-only"]["run_count"] == 1 and rows["runs-only"]["snapshot"] is None
    assert client.get(f"{API}/builds/runs-only").json()["snapshot"] is None


# ── pinning on a run ─────────────────────────────────────────────────────


def test_a_run_keeps_the_snapshot_the_build_had_when_it_started(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    scenario_id = make_scenario(client, "refund")
    pin(client, "v1", prompt="Original.", model="m1")
    first = start(client, "v1", scenario_id)

    pin(client, "v1", prompt="Edited later.", model="m2")
    second = start(client, "v1", scenario_id)

    old = client.get(f"{API}/runs/{first}").json()["build_snapshot"]
    new = client.get(f"{API}/runs/{second}").json()["build_snapshot"]
    assert (old["prompt"], old["model"]) == ("Original.", "m1")
    assert (new["prompt"], new["model"]) == ("Edited later.", "m2")


def test_a_run_of_an_unpinned_build_has_no_snapshot(client: TestClient, db: Session) -> None:
    add_rule(db, provider="mock")
    run_id = start(client, "v1", make_scenario(client, "refund"))

    assert client.get(f"{API}/runs/{run_id}").json()["build_snapshot"] is None


# ── what changed between builds ──────────────────────────────────────────


def test_the_comparison_lists_changed_fields_and_a_prompt_diff(client: TestClient, db: Session) -> None:
    changes = two_runs(
        client, db,
        {"prompt": "Greet.\nAsk the order id.\nBe brief.", "model": "m1", "settings": {"temperature": 0.4, "top_p": 1}},
        {"prompt": "Greet.\nAsk the order id.\nBe kind.", "model": "m2", "settings": {"temperature": 0.2, "top_p": 1}},
    )

    assert (changes["baseline_pinned"], changes["candidate_pinned"], changes["identical"]) == (True, True, False)
    assert changes["fields"] == [
        {"field": "model", "before": "m1", "after": "m2"},
        {"field": "temperature", "before": "0.4", "after": "0.2"},
    ]
    assert changes["prompt_diff"] == [
        {"kind": "ctx", "text": "Greet."}, {"kind": "ctx", "text": "Ask the order id."},
        {"kind": "del", "text": "Be brief."}, {"kind": "add", "text": "Be kind."},
    ]


def test_a_setting_present_on_one_side_only_counts_as_changed(client: TestClient, db: Session) -> None:
    changes = two_runs(client, db, {"settings": {}}, {"settings": {"temperature": 0.2}})

    assert changes["fields"] == [{"field": "temperature", "before": None, "after": "0.2"}]


def test_the_diff_keeps_only_a_few_lines_of_context(client: TestClient, db: Session) -> None:
    lines = [f"line {i}" for i in range(30)]
    changed = [*lines[:15], "changed", *lines[16:]]

    changes = two_runs(client, db, {"prompt": "\n".join(lines)}, {"prompt": "\n".join(changed)})

    texts = [d["text"] for d in changes["prompt_diff"]]
    assert texts == ["line 12", "line 13", "line 14", "line 15", "changed", "line 16", "line 17", "line 18"]


def test_identical_builds_are_reported_as_identical(client: TestClient, db: Session) -> None:
    changes = two_runs(client, db, {"prompt": "Same.", "model": "m"}, {"prompt": "Same.", "model": "m"})

    assert changes["identical"] is True
    assert changes["fields"] == [] and all(d["kind"] == "ctx" for d in changes["prompt_diff"])


def test_a_build_without_a_snapshot_says_so_and_has_no_diff(client: TestClient, db: Session) -> None:
    changes = two_runs(client, db, {"prompt": "Only the baseline."}, None)

    assert (changes["baseline_pinned"], changes["candidate_pinned"]) == (True, False)
    assert changes["fields"] == [] and changes["prompt_diff"] == [] and changes["identical"] is False
