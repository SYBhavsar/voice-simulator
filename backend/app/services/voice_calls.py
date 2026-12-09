"""The pool of voice calls a reviewer can evaluate.

Voice calls live in three channel-specific tables that share no base table, so the list is merged
and paginated in Python. Volumes are per-org call counts, so the set is small enough to sort in
memory.
"""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.gaf import reader
from app.gaf.db import GafNotConfigured, get_gaf_session_factory
from app.gaf.reader import GafCall
from app.models import SimulatedCall, VoiceEval
from app.schemas.voice_eval import CallPage, CallRow, ListSummary

CHANNELS = ("plivo", "whatsapp", "playground", "chatsdk")
RESULTS = ("passed", "failed", "unevaluated")

_EPOCH = datetime.min.replace(tzinfo=UTC)

def _located(call: GafCall) -> GafCall:
    """The call with its recording path made absolute on GAF's disk, where the judge and the browser read it."""
    return replace(call, recording_path=reader.recording_location(call))


def gaf_org_id() -> int:
    """The GAF organization whose calls are read. It is not voice-evals' own organization id: the two systems number
    their organizations separately."""
    org = get_settings().gaf_org_id
    if not org:
        raise GafNotConfigured("GAF_ORG_ID is not set: it says whose calls to read from GAF")
    return org


def find_voice_call(session: Session, org_id: int, call_id: str) -> GafCall | None:
    """The call in GAF, or None. ``session`` and ``org_id`` are voice-evals' own; the call is read from GAF."""
    with get_gaf_session_factory()() as gaf:
        call = reader.get_call(gaf, gaf_org_id(), call_id)
    return _located(call) if call else None


def gaf_call_recording(gaf_call_id: str) -> str | None:
    """Where GAF keeps the recording of one of its calls (an absolute path on its disk), or None."""
    with get_gaf_session_factory()() as gaf:
        call = reader.get_call(gaf, gaf_org_id(), gaf_call_id)
    return reader.recording_location(call) if call else None


def _collect(channel: str | None) -> tuple[list[GafCall], dict[int, str]]:
    org = gaf_org_id()
    with get_gaf_session_factory()() as gaf:
        calls = reader.list_calls(gaf, org)
        wanted = {c.customer_id for c in calls if isinstance(c.customer_id, int)}
        names = reader.customer_names(gaf, org, {i for i in wanted if isinstance(i, int)})
    if channel:
        calls = [c for c in calls if c.channel == channel]
    return [_located(c) for c in calls], names


def _latest_verdicts(session: Session, org_id: int) -> dict[str, VoiceEval]:
    """Every stored verdict at once: only evaluated calls have a row, so this is far smaller than
    the call list it annotates."""
    latest: dict[str, VoiceEval] = {}
    for row in session.scalars(
        select(VoiceEval).where(VoiceEval.organization_id == org_id).order_by(VoiceEval.id.asc())
    ):
        latest[row.call_id] = row
    return latest


def _row(summary: GafCall, label: str, verdict: VoiceEval | None) -> CallRow:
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
    summaries, names = _collect(channel)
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
