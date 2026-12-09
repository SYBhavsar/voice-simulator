"""Real call recordings kept as folders, imported as strict replay cases.

``real_calls/<call id>/`` holds a call's original recording, one audio clip per turn and a ``call.json`` (the turns
with who spoke, when and what, the real tool calls, which clips look doubtful). Importing makes a replay case from
it that keeps the customer's real timing and clips. The call itself stays in GAF, which owns calls. Nothing here
talks to a judge or a speech-to-text: the timing comes from the folder.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import SimulationScenario
from app.schemas.simulation import RealCallError, RealCallsImported
from app.services.promotion import unique_key

_TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{1,62}$")


class RealCallsFolderError(Exception):
    """The real calls folder is not there."""


class _Turn(BaseModel):
    speaker: Literal["agent", "customer"]
    start: float
    end: float
    text: str
    file: str
    suspect: bool = False


class _Tool(BaseModel):
    name: str | None = None


class _RealCall(BaseModel):
    call_id: str
    channel: Literal["plivo", "whatsapp", "playground"]
    recorded_on: str
    original_file: str
    duration_seconds: float
    turns: list[_Turn]
    tool_calls: list[_Tool] = []


def import_real_calls(session: Session, org_id: int) -> RealCallsImported:
    root = get_settings().real_calls_dir
    if not root.is_dir():
        raise RealCallsFolderError(f"The real calls folder was not found: {root}")
    result = RealCallsImported(imported=[], skipped=[], errors=[])
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and (p / "call.json").is_file()):
        try:
            call = _RealCall.model_validate(json.loads((folder / "call.json").read_text()))
            added = _import_one(session, org_id, folder, call)
        except (OSError, ValueError, ValidationError) as exc:  # a bad folder is reported, the others carry on
            session.rollback()
            result.errors.append(RealCallError(folder=folder.name, message=str(exc).splitlines()[0][:200]))
            continue
        (result.imported if added else result.skipped).append(call.call_id)
    return result


def _import_one(session: Session, org_id: int, folder: Path, call: _RealCall) -> bool:
    """Add the call's replayable case when it is missing; False when it was already there."""
    recording = folder / call.original_file
    if not recording.is_file():
        raise ValueError(f"the recording {call.original_file} is missing from {folder.name}")
    customer = [t for t in call.turns if t.speaker == "customer"]
    if not customer:
        raise ValueError("the call has no customer turns to replay")
    recorded = datetime.strptime(call.recorded_on, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)

    added = False  # the call itself is GAF's; only its replayable case is added here
    has_case = session.scalars(
        select(SimulationScenario.id).where(
            SimulationScenario.organization_id == org_id, SimulationScenario.source_call_id == call.call_id
        )
    ).first()
    if has_case is None:
        names = list(dict.fromkeys(t.name for t in call.tool_calls if t.name and _TOOL_NAME.match(t.name)))
        first = customer[0].text
        session.add(SimulationScenario(
            organization_id=org_id, key=unique_key(session, org_id, call.call_id),
            title=f"Real call {call.call_id[:8]} ({recorded:%d %b %Y})",
            persona="The caller from a real recorded call, replayed against a new agent version.",
            goal=f"Get what the caller wanted: {first if len(first) <= 120 else first[:119].rstrip() + '…'}",
            user_script=[t.text for t in customer], expected_tool_calls=[], forbidden_tool_calls=[],
            mocked_tools=[{"name": n, "response": {}} for n in names], adversarial=False,
            character="orig", replay_mode="strict", tags=["real"], source_call_id=call.call_id,
            customer_turns=[
                {
                    "text": t.text, "start": t.start, "end": t.end,
                    "clip": f"{folder.name}/{t.file}", "suspect": t.suspect,
                }
                for t in customer
            ],
            origin_findings=[], created_at=datetime.now(UTC),
        ))
        added = True
    session.commit()
    return added
