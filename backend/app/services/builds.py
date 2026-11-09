"""Pinned build snapshots: what a build label is (prompt, model, settings), copied onto each run that starts."""

from __future__ import annotations

import difflib
from datetime import UTC, datetime
from itertools import islice

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import BuildSnapshot, VoiceEvalRun
from app.schemas.simulation import (
    BuildChanges,
    BuildList,
    BuildOut,
    BuildSnapshotIn,
    BuildSnapshotOut,
    FieldChange,
    PromptLine,
    SettingValue,
)

CONTEXT_LINES = 3


def _out(row: BuildSnapshot | None) -> BuildSnapshotOut | None:
    if row is None:
        return None
    return BuildSnapshotOut(prompt=row.prompt, model=row.model, settings=row.settings)


def _run_counts(session: Session, org_id: int) -> dict[str, int]:
    from app.services.simulation import SIMULATED  # simulation.py imports this module, so import it late

    rows = session.execute(
        select(VoiceEvalRun.agent_version, func.count()).where(
            VoiceEvalRun.organization_id == org_id, VoiceEvalRun.source == SIMULATED,
            VoiceEvalRun.agent_version.is_not(None),
        ).group_by(VoiceEvalRun.agent_version)
    )
    return {version: count for version, count in rows if version is not None}


def _find(session: Session, org_id: int, version: str) -> BuildSnapshot | None:
    return session.scalars(
        select(BuildSnapshot).where(BuildSnapshot.organization_id == org_id, BuildSnapshot.version == version)
    ).first()


def current_snapshot(session: Session, org_id: int, version: str) -> dict[str, object] | None:
    """The build's snapshot as plain data, for a run to keep a copy of."""
    out = _out(_find(session, org_id, version))
    return out.model_dump() if out else None


def pin_build(session: Session, org_id: int, version: str, data: BuildSnapshotIn) -> BuildOut:
    now = datetime.now(UTC)
    row = _find(session, org_id, version)
    if row is None:
        row = BuildSnapshot(organization_id=org_id, version=version, created_at=now)
        session.add(row)
    row.prompt, row.model, row.settings, row.updated_at = data.prompt, data.model, dict(data.settings), now
    session.commit()
    return get_build(session, org_id, version) or BuildOut(version=version, snapshot=_out(row), run_count=0)


def get_build(session: Session, org_id: int, version: str) -> BuildOut | None:
    snapshot = _find(session, org_id, version)
    count = _run_counts(session, org_id).get(version, 0)
    if snapshot is None and count == 0:
        return None
    return BuildOut(version=version, snapshot=_out(snapshot), run_count=count)


def list_builds(session: Session, org_id: int) -> BuildList:
    counts = _run_counts(session, org_id)
    snapshots = {
        s.version: s for s in session.scalars(select(BuildSnapshot).where(BuildSnapshot.organization_id == org_id))
    }
    return BuildList(builds=[
        BuildOut(version=v, snapshot=_out(snapshots.get(v)), run_count=counts.get(v, 0))
        for v in sorted({*counts, *snapshots})
    ])


def _show(value: SettingValue | None) -> str | None:
    if value is None:
        return None
    return str(value).lower() if isinstance(value, bool) else str(value)


def changes_between(baseline: VoiceEvalRun, candidate: VoiceEvalRun) -> BuildChanges:
    """What differs between the snapshots the two runs pinned; says so when either run has none."""
    before, after = baseline.build_snapshot, candidate.build_snapshot
    if before is None or after is None:
        return BuildChanges(
            baseline_pinned=before is not None, candidate_pinned=after is not None,
            fields=[], prompt_diff=[], identical=False,
        )
    fields: list[FieldChange] = []
    if before["model"] != after["model"]:
        fields.append(FieldChange(field="model", before=before["model"], after=after["model"]))
    for key in sorted({*before["settings"], *after["settings"]}):
        old, new = before["settings"].get(key), after["settings"].get(key)
        if old != new:
            fields.append(FieldChange(field=key, before=_show(old), after=_show(new)))
    diff: list[PromptLine] = []
    lines = difflib.unified_diff(
        before["prompt"].splitlines(), after["prompt"].splitlines(), lineterm="", n=CONTEXT_LINES
    )
    for line in islice(lines, 2, None):  # the two file header lines
        if line.startswith("@@"):  # a hunk header; content lines always start with ' ', '+' or '-'
            continue
        kind = {"+": "add", "-": "del"}.get(line[:1], "ctx")
        diff.append(PromptLine(kind=kind, text=line[1:]))
    return BuildChanges(
        baseline_pinned=True, candidate_pinned=True, fields=fields, prompt_diff=diff,
        identical=not fields and before["prompt"] == after["prompt"],
    )
