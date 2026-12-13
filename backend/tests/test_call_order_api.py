"""A simulated call is read back from GAF in GAF's order, whatever this side measured, and says who ended it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.gaf.models import GafPlaygroundCall, GafVoiceChat
from app.models import SimulatedCall, VoiceEvalRun
from tests.conftest import GAF_ORG, ORG

API = "/api/v1/simulations"
GAF_CALL = "wsvoice_order1"
START = datetime(2026, 12, 13, 15, 21, 39)
# GAF's lines, in the order they were said, stamped to the second when saved: pairs share a stamp.
GAF_LINES = [("bot", "agent one", 11), ("user", "customer one", 25), ("bot", "agent two", 25),
             ("user", "customer two", 42), ("bot", "agent three", 42)]


def _gaf_call(settings: Settings) -> None:
    engine = create_engine(settings.gaf_db_url)
    with Session(engine) as gaf:
        gaf.add(GafPlaygroundCall(call_id=GAF_CALL, org_id=GAF_ORG, channel="playground", customer_id="1"))
        for role, text, at in GAF_LINES:
            gaf.add(GafVoiceChat(
                org_id=GAF_ORG, call_id=GAF_CALL, role=role, type="audio_call_transcript",
                message={"content": text}, created_at=START + timedelta(seconds=at),
            ))
        gaf.commit()
    engine.dispose()


def _store(db: Session, doc: dict[str, Any]) -> str:
    run = VoiceEvalRun(
        organization_id=ORG, trigger="simulation", source="simulated", status="completed",
        started_at=datetime.now(UTC), total_calls=1,
    )
    db.add(run)
    db.flush()
    call_id = f"sim-{run.id}-case"
    db.add(SimulatedCall(
        organization_id=ORG, run_id=run.id, call_id=call_id, scenario_key="case", scenario_title="Case", trial=1,
        agent_version="agent-v1", stage="done", gaf_call_id=GAF_CALL, created_at=datetime.now(UTC),
        conversation={"expected_tool_calls": [], "forbidden_tool_calls": [], **doc},
    ))
    db.commit()
    return call_id


@pytest.fixture
def stored(db: Session, settings: Settings) -> Session:
    _gaf_call(settings)
    return db


def _detail(client: TestClient, call_id: str) -> dict[str, Any]:
    response = client.get(f"{API}/calls/{call_id}")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def test_the_call_reads_back_in_the_order_gaf_saved_it(client: TestClient, stored: Session) -> None:
    call_id = _store(stored, {"times_source": "gaf"})

    detail = _detail(client, call_id)

    assert [t["text"] for t in detail["turns"]] == [text for _, text, _ in GAF_LINES]
    assert [t["speaker"] for t in detail["turns"]] == ["agent", "customer", "agent", "customer", "agent"]
    assert detail["times_source"] == "gaf"


def test_measured_times_are_used_when_they_fit_every_line_and_the_order_does_not_change(
    client: TestClient, stored: Session
) -> None:
    heard = {"agent": [[2.0, 10.4], [17.9, 24.7], [33.5, 42.1]], "customer": [[12.0, 17.0], [25.0, 33.0]]}
    call_id = _store(stored, {"times_source": "measured", "turn_times": heard})

    detail = _detail(client, call_id)

    assert [t["text"] for t in detail["turns"]] == [text for _, text, _ in GAF_LINES]
    assert [t["start"] for t in detail["turns"]] == [2.0, 12.0, 17.9, 25.0, 33.5]
    assert detail["times_source"] == "measured"


def test_one_side_that_does_not_fit_leaves_the_whole_call_on_gafs_clock(client: TestClient, stored: Session) -> None:
    """The agent has times for all three lines, the caller for one of two: nothing is mixed."""
    heard = {"agent": [[2.0, 10.4], [17.9, 24.7], [33.5, 42.1]], "customer": [[12.0, 17.0]]}
    call_id = _store(stored, {"times_source": "measured", "turn_times": heard})

    detail = _detail(client, call_id)

    assert [t["text"] for t in detail["turns"]] == [text for _, text, _ in GAF_LINES]
    assert detail["times_source"] == "gaf"
    assert 2.0 not in [t["start"] for t in detail["turns"]]


def test_a_call_from_before_times_were_labelled_is_shown_on_gafs_clock(client: TestClient, stored: Session) -> None:
    call_id = _store(stored, {"turn_times": {"agent": [[2.0, 9.0]] * 3, "customer": [[3.0, 4.0]] * 2}})

    assert _detail(client, call_id)["times_source"] == "gaf"


@pytest.mark.parametrize(("reason", "who"), [
    ("goal_reached", "caller"), ("agent_ended", "agent"), ("max_length", "time limit"), ("stuck", "silence"),
])
def test_the_call_says_who_ended_it(client: TestClient, stored: Session, reason: str, who: str) -> None:
    call_id = _store(stored, {"times_source": "gaf", "end_reason": reason})

    detail = _detail(client, call_id)

    assert detail["ended_by"] == who
    assert detail["end_reason"] == reason
