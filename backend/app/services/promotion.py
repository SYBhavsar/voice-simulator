"""Turn a production call into a test case, keeping a link back to the call. Read-only on the call."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.asr.factory import transcribe
from app.config import get_settings
from app.conversation import Conversation, Source, Speaker
from app.gaf import reader
from app.gaf.db import get_gaf_session_factory
from app.models import SimulationScenario, VoiceEval
from app.services.simulation import SimulationValidationError
from app.services.voice_calls import find_voice_call, gaf_org_id
from app.storage import resolve


class CallNotFoundError(Exception):
    """There is no such call in this organization."""


def unique_key(session: Session, org_id: int, call_id: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", f"promoted_{call_id}".lower()).strip("_")[:56]
    taken = set(session.scalars(select(SimulationScenario.key).where(SimulationScenario.organization_id == org_id)))
    key, n = base, 1
    while key in taken:
        n += 1
        key = f"{base}_{n}"
    return key


def _shorten(text: str, limit: int = 120) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _customer_lines(transcript: list[dict[str, Any]]) -> list[str]:
    """What the customer said. The evaluator stores turns as role "user"/"bot" with the words in "content";
    "speaker" ("customer"/"agent") with "text" is accepted too."""
    lines: list[str] = []
    for turn in transcript:
        who = turn.get("role") or turn.get("speaker")
        words = turn.get("content") or turn.get("text")
        if who in ("user", "customer") and words:
            lines.append(str(words))
    return lines


def _findings(verdict: VoiceEval | None) -> list[Any]:
    return list(((verdict.judge_verdict if verdict else None) or {}).get("errors") or [])


def _gaf_transcript(call_id: str) -> list[dict[str, Any]]:
    """The call's spoken lines as GAF saved them, in the shape the judge's transcript has."""
    with get_gaf_session_factory()() as gaf:
        lines = reader.transcript(gaf, gaf_org_id(), call_id)
    return [{"role": "user" if line.speaker is Speaker.CUSTOMER else "bot", "content": line.text} for line in lines]


def _customer_timing(recording_path: str | None, call_id: str, script: list[str]) -> list[dict[str, Any]]:
    """When the customer spoke, from the speech-to-text of the recording; empty when it cannot be used. It is
    used only if it hears exactly as many customer turns as the transcript has, so each can be matched."""
    path = resolve(recording_path) if recording_path else None
    if path is None:
        return []
    try:
        heard = transcribe(
            Conversation(call_id=call_id, source=Source.PRODUCTION, audio_path=str(path)), get_settings().asr_provider
        ).turns
    except Exception:  # noqa: BLE001 - any failure to read the recording just means there is no timing
        return []
    spoken = sorted((t for t in heard if t.speaker is Speaker.CUSTOMER), key=lambda t: t.start)
    if len(spoken) != len(script):
        return []
    return [{"text": text, "start": turn.start, "end": turn.end} for text, turn in zip(script, spoken, strict=True)]


def replay_note(row: SimulationScenario) -> str | None:
    """Why a promoted case can only be replayed from its script, or None when it can be replayed strictly."""
    if row.source_call_id is not None and not row.customer_turns:
        return (
            "The recording gave no usable timing for the customer's turns, so this case replays from its script. "
            "Strict replay needs the speech-to-text to hear every customer turn in the transcript."
        )
    return None


def promote_call(session: Session, org_id: int, call_id: str) -> tuple[SimulationScenario, bool]:
    """The case for this call, and whether this call created it. Promoting twice returns the same case."""
    call = find_voice_call(session, org_id, call_id)
    if call is None:
        raise CallNotFoundError(call_id)
    existing = session.scalars(
        select(SimulationScenario).where(
            SimulationScenario.organization_id == org_id, SimulationScenario.source_call_id == call_id
        )
    ).first()
    if existing is not None:
        return existing, False

    verdict = session.scalars(
        select(VoiceEval)
        .where(VoiceEval.organization_id == org_id, VoiceEval.call_id == call_id)
        .order_by(VoiceEval.id.desc())
    ).first()
    # The words are the judge's transcript when the call has been evaluated; otherwise GAF's own, so a call does not
    # have to be judged (and paid for) before it can become a case.
    transcript = (verdict.transcript if verdict else None) or _gaf_transcript(call_id)
    if not transcript:
        raise SimulationValidationError(
            "GAF has no transcript for this call, so there is nothing to build a case from."
        )
    script = _customer_lines(transcript)
    if not script:
        raise SimulationValidationError("The transcript has no customer turns to build a test case from.")

    timing = _customer_timing(call.recording_path, call_id, script)
    row = SimulationScenario(
        organization_id=org_id, key=unique_key(session, org_id, call_id), title=f"Replay of call {call_id}",
        persona="The caller from a real production call, replayed against a new agent version.",
        goal=f"Get what the caller wanted: {_shorten(script[0])}", user_script=script,
        expected_tool_calls=[], forbidden_tool_calls=[], mocked_tools=[], adversarial=False,
        character="orig", replay_mode="strict" if timing else "script", customer_turns=timing,
        source_call_id=call_id, origin_findings=_findings(verdict),
        created_at=datetime.now(UTC),
    )
    session.add(row)
    session.commit()
    return row, True
