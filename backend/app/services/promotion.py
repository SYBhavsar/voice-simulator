"""Turn a production call into a test case, keeping a link back to the call. Read-only on the call."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.asr.factory import transcribe
from app.config import get_settings
from app.conversation import Conversation, Source, Speaker
from app.gaf import reader
from app.gaf.db import get_gaf_session_factory
from app.models import SimulationScenario, VoiceEval
from app.schemas.simulation import (
    CallCasePreview,
    CallPreviewItem,
    PromoteBatchItem,
    PromoteEdits,
)
from app.services.simulation import SimulationValidationError, scenario_to_out
from app.services.voice_calls import find_voice_call, gaf_org_id
from app.simulation.generator import describe_call
from app.storage import resolve

_TIMING: dict[tuple[str, str, tuple[str, ...]], list[dict[str, Any]]] = {}  # speech-to-text costs money: once per call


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
    cache_key = (call_id, str(path), tuple(script))
    if cache_key in _TIMING:
        return _TIMING[cache_key]
    try:
        heard = transcribe(
            Conversation(call_id=call_id, source=Source.PRODUCTION, audio_path=str(path)), get_settings().asr_provider
        ).turns
    except Exception:  # noqa: BLE001 - any failure to read the recording just means there is no timing
        return []
    spoken = sorted((t for t in heard if t.speaker is Speaker.CUSTOMER), key=lambda t: t.start)
    if len(spoken) != len(script):
        return []
    timing = [{"text": text, "start": turn.start, "end": turn.end} for text, turn in zip(script, spoken, strict=True)]
    _TIMING[cache_key] = timing
    return timing


def replay_note(row: SimulationScenario) -> str | None:
    """Why a promoted case can only be replayed from its script, or None when it can be replayed strictly."""
    if row.source_call_id is not None and not row.customer_turns:
        return (
            "The recording gave no usable timing for the customer's turns, so this case replays from its script. "
            "Strict replay needs the speech-to-text to hear every customer turn in the transcript."
        )
    return None


def _existing(session: Session, org_id: int, call_id: str) -> SimulationScenario | None:
    return session.scalars(
        select(SimulationScenario).where(
            SimulationScenario.organization_id == org_id, SimulationScenario.source_call_id == call_id
        )
    ).first()


@dataclass(frozen=True)
class CallMaterial:
    """What a call offers a case: what the customer said, what the judge found, and when the customer spoke."""

    call_id: str
    script: list[str]
    findings: list[Any]
    transcript: list[dict[str, Any]]
    timing: list[dict[str, Any]]
    title: str
    goal: str


def _speaker_lines(transcript: list[dict[str, Any]]) -> list[tuple[str, str]]:
    lines: list[tuple[str, str]] = []
    for turn in transcript:
        who = turn.get("role") or turn.get("speaker")
        words = turn.get("content") or turn.get("text")
        if words:
            lines.append(("Customer" if who in ("user", "customer") else "Agent", str(words)))
    return lines


def _material(session: Session, org_id: int, call_id: str) -> CallMaterial:
    """Read the call and make ready to build a case from it. Writes nothing."""
    call = find_voice_call(session, org_id, call_id)
    if call is None:
        raise CallNotFoundError(call_id)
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
    findings = _findings(verdict)
    messages = [str(f.get("message", "")) for f in findings if isinstance(f, dict)]
    title, goal = describe_call(get_settings().generator_provider, _speaker_lines(transcript), script, messages)
    return CallMaterial(
        call_id=call_id, script=script, findings=findings, transcript=transcript, title=title, goal=goal,
        timing=_customer_timing(call.recording_path, call_id, script),
    )


def behaviour_from(findings: list[Any]) -> str | None:
    """The judge's findings as the behaviour a regression case expects: the agent must not repeat them."""
    messages = [str(f.get("message", "")).strip() for f in findings if isinstance(f, dict) and f.get("message")]
    if not messages:
        return None
    return "The agent must not repeat what went wrong in the original call:\n" + "\n".join(f"- {m}" for m in messages)


def preview_call(session: Session, org_id: int, call_id: str) -> CallPreviewItem:
    """What promoting this call would make, as an editable preview. Nothing is saved."""
    existing = _existing(session, org_id, call_id)
    if existing is not None:
        return CallPreviewItem(call_id=call_id, status="existing", existing_case_id=existing.id)
    try:
        material = _material(session, org_id, call_id)
    except CallNotFoundError:
        return CallPreviewItem(call_id=call_id, status="failed", reason="Call not found.")
    except SimulationValidationError as exc:
        return CallPreviewItem(call_id=call_id, status="failed", reason=str(exc))
    strict = bool(material.timing)
    return CallPreviewItem(call_id=call_id, status="new", preview=CallCasePreview(
        title=material.title, goal=material.goal,
        persona="The caller from a real production call, replayed against a new agent version.",
        user_script=material.script, origin_findings=material.findings,
        expected_behaviour=behaviour_from(material.findings),
        replay_mode="strict" if strict else "script", strict_available=strict,
        replay_note=None if strict else replay_note(_stub(call_id)), tool_names=_tools_of(call_id),
    ))


def _stub(call_id: str) -> SimulationScenario:
    return SimulationScenario(source_call_id=call_id, customer_turns=[])


def _tools_of(call_id: str) -> list[str]:
    try:
        with get_gaf_session_factory()() as gaf:
            return reader.tool_names(gaf, gaf_org_id(), call_id)
    except Exception:  # noqa: BLE001 - the tool list is a convenience; a preview does not need it
        return []


def promote_call(
    session: Session, org_id: int, call_id: str, edits: PromoteEdits | None = None
) -> tuple[SimulationScenario, bool]:
    """The case for this call, and whether this call created it. Promoting twice returns the same case. ``edits``
    are what the person changed in the preview."""
    if find_voice_call(session, org_id, call_id) is None:
        raise CallNotFoundError(call_id)
    existing = _existing(session, org_id, call_id)
    if existing is not None:
        return existing, False

    material = _material(session, org_id, call_id)
    edits = edits or PromoteEdits(call_id=call_id)
    mode = edits.replay_mode or ("strict" if material.timing else "script")
    if mode == "strict" and not material.timing:
        raise SimulationValidationError(
            "Strict replay needs the recording to give timing for every customer turn; this one does not. "
            "Choose the script replay."
        )
    script = edits.user_script or material.script
    row = SimulationScenario(
        organization_id=org_id, key=unique_key(session, org_id, call_id), title=edits.title or material.title,
        persona=edits.persona or "The caller from a real production call, replayed against a new agent version.",
        goal=edits.goal or material.goal, user_script=script,
        expected_tool_calls=[t.model_dump() for t in edits.expected_tool_calls or []],
        forbidden_tool_calls=edits.forbidden_tool_calls or [],
        mocked_tools=[m.model_dump() for m in edits.mocked_tools or []], adversarial=False,
        conditions=(edits.conditions.model_dump() if edits.conditions else {}),
        tags=edits.tags or [], expected_behaviour=(edits.expected_behaviour or "").strip() or None,
        character=edits.character or "orig", replay_mode=mode,
        customer_turns=material.timing if script == material.script else [],
        source_call_id=call_id, origin_findings=material.findings, created_at=datetime.now(UTC),
    )
    if mode == "strict" and not row.customer_turns:
        raise SimulationValidationError("Strict replay needs the customer's original lines; the script was changed.")
    session.add(row)
    session.commit()
    return row, True


def promote_batch(session: Session, org_id: int, items: list[dict[str, Any]]) -> list[PromoteBatchItem]:
    """Promote each call on its own: one that cannot be promoted fails with its reason and the rest still save."""
    results: list[PromoteBatchItem] = []
    for raw in items:
        call_id = str(raw.get("call_id", ""))
        try:
            edits = PromoteEdits.model_validate(raw)
            row, created = promote_call(session, org_id, call_id, edits)
            results.append(PromoteBatchItem(
                call_id=call_id, status="created" if created else "existing", scenario=scenario_to_out(row)
            ))
        except ValidationError as exc:
            reason = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            results.append(PromoteBatchItem(call_id=call_id, status="failed", reason=reason))
        except CallNotFoundError:
            results.append(PromoteBatchItem(call_id=call_id, status="failed", reason="Call not found."))
        except SimulationValidationError as exc:
            session.rollback()
            results.append(PromoteBatchItem(call_id=call_id, status="failed", reason=str(exc)))
    return results
