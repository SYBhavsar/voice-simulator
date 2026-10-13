"""The pool of voice calls a reviewer can evaluate.

Voice calls live in three channel-specific tables that share no base table, so the list is merged
and paginated in Python. Volumes are per-org call counts, so the set is small enough to sort in
memory.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Customer,
    PlaygroundVoiceCall,
    PlivoVoiceCall,
    SimulatedCall,
    VoiceEval,
    WhatsappVoiceCall,
)
from app.schemas.voice_eval import CallPage, CallRow, ListSummary

CHANNELS = ("plivo", "whatsapp", "playground", "chatsdk")
RESULTS = ("passed", "failed", "unevaluated")

_EPOCH = datetime.min.replace(tzinfo=UTC)


@dataclass
class CallSummary:
    call_id: str
    channel: str
    direction: str | None
    status: str | None
    duration_seconds: int | None
    started_at: datetime | None
    ended_at: datetime | None
    caller_id: str | None
    business_caller_id: str | None
    customer_id: int | str | None
    recording_path: str | None

    @property
    def has_recording(self) -> bool:
        return bool(self.recording_path)


def _plivo(row: PlivoVoiceCall) -> CallSummary:
    return CallSummary(
        call_id=row.call_id, channel="plivo", direction=row.direction, status=row.status,
        duration_seconds=row.talk_duration_seconds, started_at=row.initiation_time, ended_at=row.end_time,
        caller_id=row.customer_caller_id, business_caller_id=row.business_caller_id,
        customer_id=row.customer_id, recording_path=row.agf_recording_path or row.ext_recording_path,
    )


def _whatsapp(row: WhatsappVoiceCall) -> CallSummary:
    return CallSummary(
        call_id=row.call_id, channel="whatsapp", direction=row.direction, status=row.status,
        duration_seconds=row.duration_seconds, started_at=row.started_at, ended_at=row.ended_at,
        caller_id=row.customer_caller_id, business_caller_id=row.business_caller_id,
        customer_id=row.customer_id, recording_path=row.agf_recording_path or row.ext_recording_path,
    )


def _playground(row: PlaygroundVoiceCall) -> CallSummary:
    # Playground rows keep the caller as free text, not a customers.id reference.
    return CallSummary(
        call_id=row.call_id, channel=row.channel, direction=None, status=None,
        duration_seconds=row.duration_seconds, started_at=row.started_at, ended_at=row.ended_at,
        caller_id=row.customer_id, business_caller_id=None, customer_id=None,
        recording_path=row.recording_path,
    )


def find_voice_call(session: Session, org_id: int, call_id: str) -> CallSummary | None:
    plivo = session.scalars(
        select(PlivoVoiceCall).where(PlivoVoiceCall.org_id == org_id, PlivoVoiceCall.call_id == call_id)
    ).first()
    if plivo:
        return _plivo(plivo)
    whatsapp = session.scalars(
        select(WhatsappVoiceCall).where(WhatsappVoiceCall.org_id == org_id, WhatsappVoiceCall.call_id == call_id)
    ).first()
    if whatsapp:
        return _whatsapp(whatsapp)
    playground = session.scalars(
        select(PlaygroundVoiceCall).where(
            PlaygroundVoiceCall.org_id == org_id, PlaygroundVoiceCall.call_id == call_id
        )
    ).first()
    return _playground(playground) if playground else None


def _collect(session: Session, org_id: int, channel: str | None) -> list[CallSummary]:
    summaries: list[CallSummary] = []
    if channel in (None, "plivo"):
        summaries += [
            _plivo(r) for r in session.scalars(select(PlivoVoiceCall).where(PlivoVoiceCall.org_id == org_id))
        ]
    if channel in (None, "whatsapp"):
        summaries += [
            _whatsapp(r)
            for r in session.scalars(select(WhatsappVoiceCall).where(WhatsappVoiceCall.org_id == org_id))
        ]
    if channel in (None, "playground", "chatsdk"):
        query = select(PlaygroundVoiceCall).where(PlaygroundVoiceCall.org_id == org_id)
        if channel:
            query = query.where(PlaygroundVoiceCall.channel == channel)
        summaries += [_playground(r) for r in session.scalars(query)]
    return summaries


def _customer_names(session: Session, summaries: list[CallSummary]) -> dict[int, str]:
    ids = {s.customer_id for s in summaries if isinstance(s.customer_id, int)}
    if not ids:
        return {}
    return {c.id: c.name for c in session.scalars(select(Customer).where(Customer.id.in_(ids)))}


def _latest_verdicts(session: Session, org_id: int) -> dict[str, VoiceEval]:
    """Every stored verdict at once: only evaluated calls have a row, so this is far smaller than
    the call list it annotates."""
    latest: dict[str, VoiceEval] = {}
    for row in session.scalars(
        select(VoiceEval).where(VoiceEval.organization_id == org_id).order_by(VoiceEval.id.asc())
    ):
        latest[row.call_id] = row
    return latest


def _row(summary: CallSummary, label: str, verdict: VoiceEval | None) -> CallRow:
    findings = (verdict.judge_verdict or {}).get("errors") or [] if verdict else []
    ran_at = verdict.judge_ran_at if verdict else None
    return CallRow(
        call_id=summary.call_id,
        channel=summary.channel,
        direction=summary.direction,
        status=summary.status,
        duration_seconds=summary.duration_seconds,
        started_at=summary.started_at,
        ended_at=summary.ended_at,
        caller_id=summary.caller_id,
        business_caller_id=summary.business_caller_id,
        customer_id=summary.customer_id,
        has_recording=summary.has_recording,
        customer_label=label,
        eval_id=verdict.id if verdict else None,
        evaluated=bool(verdict and ran_at is not None),
        passed=verdict.passed if verdict else None,
        error=verdict.error if verdict else None,
        evaluated_at=str(ran_at) if ran_at else None,
        finding_count=len(findings),
    )


def _matches(row: CallRow, term: str) -> bool:
    haystack = (row.call_id, row.caller_id, row.business_caller_id, row.customer_label)
    if any(f and term in str(f).lower() for f in haystack):
        return True
    # Record ids are matched whole, so "12" does not pull in eval 120 or customer 312.
    return term in (str(row.eval_id), str(row.customer_id))


def _summarise(rows: list[CallRow]) -> ListSummary:
    evaluated = [r for r in rows if r.evaluated]
    passed = sum(1 for r in evaluated if r.passed)
    return ListSummary(
        total=len(rows),
        evaluated=len(evaluated),
        passed=passed,
        failed=len(evaluated) - passed,
        not_evaluated=len(rows) - len(evaluated),
        pass_rate=round(passed / len(evaluated) * 100) if evaluated else 0,
    )


def _matches_result(row: CallRow, result: str) -> bool:
    if result == "passed":
        return row.evaluated and bool(row.passed)
    if result == "failed":
        return row.evaluated and not row.passed
    return not row.evaluated


def build_rows(session: Session, org_id: int, channel: str | None) -> list[CallRow]:
    summaries = _collect(session, org_id, channel)
    names = _customer_names(session, summaries)
    verdicts = _latest_verdicts(session, org_id)
    rows: list[CallRow] = []
    for s in summaries:
        label = (names.get(s.customer_id) if isinstance(s.customer_id, int) else None) or s.caller_id or s.call_id
        rows.append(_row(s, label, verdicts.get(s.call_id)))
    return rows


def list_voice_calls(
    session: Session,
    org_id: int,
    *,
    search: str | None = None,
    channel: str | None = None,
    result: str | None = None,
    page: int = 1,
    per_page: int = 15,
    evaluated_only: bool = False,
) -> CallPage:
    """One page of the org's voice calls with their verdicts, newest first.

    ``summary`` deliberately ignores ``result``: the header cards describe everything the search
    and channel filters match, so clicking one to filter never changes the totals.
    """
    rows = build_rows(session, org_id, channel)
    if search and search.strip():
        term = search.strip().lower()
        rows = [r for r in rows if _matches(r, term)]
    if evaluated_only:
        rows = [r for r in rows if r.eval_id is not None]
    summary = _summarise(rows)
    if result:
        rows = [r for r in rows if _matches_result(r, result)]
    rows.sort(key=lambda r: r.started_at or _EPOCH, reverse=True)

    start = (page - 1) * per_page
    return CallPage(
        data=rows[start : start + per_page],
        current_page=page,
        per_page=per_page,
        total=len(rows),
        last_page=math.ceil(len(rows) / per_page) if rows else 1,
        summary=summary,
    )


def unevaluated_recorded_call_ids(session: Session, org_id: int) -> list[str]:
    """Every call with a recording that has never been evaluated; what "run now" queues."""
    return [r.call_id for r in build_rows(session, org_id, None) if r.has_recording and r.eval_id is None]


def describe_calls(session: Session, org_id: int, call_ids: list[str]) -> dict[str, tuple[str, str]]:
    """(channel, caller label) per call id, for rows that know only the id (a run's results)."""
    wanted = set(call_ids)
    described = {
        r.call_id: (r.channel, r.customer_label) for r in build_rows(session, org_id, None) if r.call_id in wanted
    }
    missing = wanted - set(described)
    if missing:
        # Simulated calls live in their own table; label them by scenario and trial.
        for sim in session.scalars(
            select(SimulatedCall).where(SimulatedCall.organization_id == org_id, SimulatedCall.call_id.in_(missing))
        ):
            described[sim.call_id] = ("simulated", f"{sim.scenario_title} (trial {sim.trial})")
    return described
