"""Seed the demo: org user, judge rule, ~20 fake calls across channels, sample audio and some
pre-evaluated results.  Run with ``uv run python -m app.seed``.

Idempotent: rows that already exist (matched by call_id / name) are left alone, so it never
clobbers data imported from the source project.  ``--no-calls`` seeds only the user and the rule.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import struct
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_session_factory
from app.models import (
    Customer,
    GoldenLabel,
    PlaygroundVoiceCall,
    PlivoVoiceCall,
    User,
    VoiceEval,
    WhatsappVoiceCall,
)
from app.services.recordings import import_recordings, recordings_folder, write_demo_recordings
from app.services.rules import seed_default_rule
from app.services.runs import complete_voice_run_if_finished, record_voice_run_result, start_voice_run
from app.services.simulation import DEFAULT_SCENARIOS, seed_scenarios
from app.services.voice_runner import evaluate_voice_call

SAMPLE_COUNT = 6
CUSTOMERS = ["Aarav Mehta", "Priya Nair", "Rohan Gupta", "Sneha Iyer", "Vikram Rao", "Anita Desai"]


def write_sample_audio(directory: Path) -> list[str]:
    """Generate short tone-sequence WAVs standing in for recordings; returns storage-relative paths."""
    directory.mkdir(parents=True, exist_ok=True)
    rate = 16000
    paths: list[str] = []
    for index in range(SAMPLE_COUNT):
        relative = f"recordings/sample-{index + 1}.wav"
        target = directory / relative
        paths.append(relative)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        base = 180 + index * 40
        with wave.open(str(target), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(rate)
            frames = bytearray()
            for second in range(4 + index):
                freq = base * (1 + 0.25 * (second % 3))
                for n in range(rate):
                    envelope = 0.5 * (1 - math.cos(2 * math.pi * n / rate))
                    frames += struct.pack("<h", int(9000 * envelope * math.sin(2 * math.pi * freq * n / rate)))
            out.writeframes(bytes(frames))
    return paths


def _ensure_user(session: Session) -> int:
    settings = get_settings()
    if session.get(User, settings.demo_user_id) is None:
        session.add(User(id=settings.demo_user_id, name=settings.demo_user_name))
        session.commit()
    return settings.demo_user_id


def _ensure_customers(session: Session) -> list[int]:
    existing = {c.name: c.id for c in session.scalars(select(Customer))}
    for name in CUSTOMERS:
        if name not in existing:
            row = Customer(name=name)
            session.add(row)
            session.flush()
            existing[name] = row.id
    session.commit()
    return [existing[n] for n in CUSTOMERS]


def _seed_calls(session: Session, org_id: int, audio: list[str], customers: list[int]) -> list[str]:
    """Insert ~20 calls (skipping any that exist); returns every seeded call id."""
    now = datetime.now(UTC)
    ids: list[str] = []

    def exists(model: type[PlivoVoiceCall] | type[WhatsappVoiceCall] | type[PlaygroundVoiceCall], cid: str) -> bool:
        return session.scalars(select(model.id).where(model.call_id == cid)).first() is not None

    for i in range(9):
        cid = f"plivo-demo-{i + 1:03d}"
        ids.append(cid)
        if exists(PlivoVoiceCall, cid):
            continue
        start = now - timedelta(hours=7 * i + 2)
        has_recording = i not in (3, 7)  # two calls with no recording → errored state
        talk = 60 + i * 23
        session.add(PlivoVoiceCall(
            call_id=cid, org_id=org_id, direction="inbound" if i % 3 else "outbound",
            customer_caller_id=f"+9198765{43210 + i}", business_caller_id="+912245678900",
            status="completed", initiation_time=start, answer_time=start + timedelta(seconds=6),
            end_time=start + timedelta(seconds=talk + 6), billed_duration_seconds=talk + 6,
            talk_duration_seconds=talk, call_state="answer", customer_id=customers[i % len(customers)],
            agf_recording_path=audio[i % len(audio)] if has_recording else None,
            created_at=start, updated_at=start,
        ))
    for i in range(6):
        cid = f"wacid.demo-{i + 1:03d}"
        ids.append(cid)
        if exists(WhatsappVoiceCall, cid):
            continue
        start = now - timedelta(hours=11 * i + 5)
        # The last one points at a file that was never stored → "file missing" errored state.
        recording = "recordings/missing-file.wav" if i == 5 else audio[(i + 2) % len(audio)]
        session.add(WhatsappVoiceCall(
            call_id=cid, org_id=org_id, customer_id=customers[(i + 2) % len(customers)],
            customer_caller_id=f"+9199887{76540 + i}", business_caller_id="+912245678901",
            status="completed", direction="inbound", started_at=start,
            ended_at=start + timedelta(seconds=90 + i * 11), duration_seconds=90 + i * 11,
            ai_provider="gemini", agf_recording_path=recording, created_at=start, updated_at=start,
        ))
    for i in range(5):
        cid = f"playground-demo-{i + 1:03d}"
        ids.append(cid)
        if exists(PlaygroundVoiceCall, cid):
            continue
        start = now - timedelta(hours=13 * i + 1)
        session.add(PlaygroundVoiceCall(
            call_id=cid, org_id=org_id, channel="playground" if i % 2 == 0 else "chatsdk",
            customer_id=f"tester-{i + 1}", ai_provider="openai" if i % 2 else "gemini",
            recording_path=audio[(i + 4) % len(audio)] if i != 2 else None,
            started_at=start, ended_at=start + timedelta(seconds=45 + i * 9), duration_seconds=45 + i * 9,
            created_at=start, updated_at=start,
        ))
    session.commit()
    return ids


def _preevaluate(session: Session, org_id: int, user_id: int, call_ids: list[str]) -> None:
    """Evaluate the first calls with the mock judge so the UI opens with pass, fail and errored rows."""
    already = set(session.scalars(select(VoiceEval.call_id).where(VoiceEval.organization_id == org_id)))
    pending = [c for c in call_ids[:12] if c not in already]
    if not pending:
        return
    run = start_voice_run(session, org_id=org_id, call_count=len(pending), trigger="selected", triggered_by=user_id)
    for call_id in pending:
        outcome = evaluate_voice_call(session, org_id, call_id)
        record_voice_run_result(
            session, run.id, org_id=org_id, call_id=call_id, status=outcome.status,
            finding_count=outcome.finding_count, error=outcome.error, rule_id=outcome.rule_id,
            rule_version=outcome.rule_version, prompt_hash=outcome.prompt_hash,
            judge_provider=outcome.judge_provider, judge_model=outcome.judge_model,
            findings=outcome.findings, turn_count=outcome.turn_count, metrics=outcome.metrics,
                    criteria=outcome.criteria,
        )
    complete_voice_run_if_finished(session, run.id)


def _seed_golden_labels(session: Session, org_id: int) -> None:
    """Demo human labels so Judge Validation has something to measure. They follow the mock judge's
    verdicts with about one in eight flipped, so the report shows some disagreement; they are not
    real human judgement and are marked as seeded."""
    if session.scalars(select(GoldenLabel.id).where(GoldenLabel.organization_id == org_id)).first() is not None:
        return
    now = datetime.now(UTC)
    for row in session.scalars(select(VoiceEval).where(VoiceEval.organization_id == org_id)):
        for criterion in (row.judge_verdict or {}).get("criteria") or []:
            digest = hashlib.sha256(f"label:{row.call_id}:{criterion['id']}".encode()).digest()
            flipped = digest[0] % 8 == 0
            session.add(
                GoldenLabel(
                    organization_id=org_id, call_id=row.call_id, criterion_id=criterion["id"],
                    passed=criterion["passed"] != flipped, labeled_by="demo-seed",
                    note="Seeded demo label", created_at=now, updated_at=now,
                )
            )
    session.commit()


def seed(with_calls: bool = True) -> None:
    settings = get_settings()
    with get_session_factory()() as session:
        user_id = _ensure_user(session)
        created = seed_default_rule(session, settings.demo_org_id, user_id, rubric=True)
        print(f"voice judge rule: {'created' if created else 'already present'}")
        print(f"simulation scenarios added: {seed_scenarios(session, settings.demo_org_id)}")
        write_demo_recordings(recordings_folder(), DEFAULT_SCENARIOS)
        result = import_recordings(session, settings.demo_org_id)
        print(f"demo recordings imported: {result.imported}")
        if not with_calls:
            return
        audio = write_sample_audio(settings.storage_dir)
        customers = _ensure_customers(session)
        call_ids = _seed_calls(session, settings.demo_org_id, audio, customers)
        _preevaluate(session, settings.demo_org_id, user_id, call_ids)
        _seed_golden_labels(session, settings.demo_org_id)
        print(f"seeded {len(call_ids)} calls, {len(audio)} audio files in {settings.storage_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the voice evals demo")
    parser.add_argument("--no-calls", action="store_true", help="seed only the demo user and judge rule")
    seed(with_calls=not parser.parse_args().no_calls)


if __name__ == "__main__":
    main()
