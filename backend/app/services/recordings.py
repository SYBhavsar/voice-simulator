"""Pre-recorded calls that stand in for live ones. A recording and a small JSON file beside it (what the
call was and what the agent's logs say it did) are dropped in a folder and imported; a recorded simulation
then scores them exactly as it would score a call that had just happened."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.asr.factory import transcribe
from app.config import get_settings
from app.conversation import Conversation, ExpectedToolCall, Source, Speaker, ToolCall, Turn
from app.models import ScenarioRecording, SimulationScenario
from app.schemas.simulation import ImportProblem, ImportResult, RecordingSidecar
from app.simulation.audio import write_tone_wav
from app.simulation.base import Scenario
from app.simulation.mock import _digest, _mutate, render_call

RECORDINGS_DIR = "scenario_recordings"


def recordings_folder() -> Path:
    return get_settings().storage_dir / RECORDINGS_DIR


def import_recordings(session: Session, org_id: int) -> ImportResult:
    """Read every sidecar JSON in the folder and add or update its recording. Re-importing is safe; a file
    that cannot be used is reported, not fatal."""
    folder = recordings_folder()
    keys = set(session.scalars(select(SimulationScenario.key).where(SimulationScenario.organization_id == org_id)))
    imported = updated = 0
    problems: list[ImportProblem] = []
    now = datetime.now(UTC)

    for sidecar in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        def fail(message: str, name: str = sidecar.name) -> None:
            problems.append(ImportProblem(file=name, problem=message))

        try:
            data = RecordingSidecar.model_validate_json(sidecar.read_text())
        except (ValidationError, ValueError, OSError) as exc:
            first = exc.errors()[0] if isinstance(exc, ValidationError) and exc.errors() else None
            where = ".".join(str(p) for p in first["loc"]) if first else ""
            fail(f"{where}: {first['msg']}" if where and first else first["msg"] if first else str(exc))
            continue
        if Path(data.audio).name != data.audio:
            fail("audio must be a file name beside this JSON, not a path")
            continue
        if not (folder / data.audio).is_file():
            fail(f"audio file '{data.audio}' is not in the folder")
            continue
        if data.scenario_key not in keys:
            fail(f"unknown scenario '{data.scenario_key}'")
            continue
        if data.turns and any(t.end < t.start for t in data.turns):
            fail("a turn ends before it starts")
            continue

        turns = [t.model_dump() for t in data.turns] if data.turns else None
        duration = data.duration_seconds or (max(t["end"] for t in turns) if turns else None)
        fields: dict[str, Any] = {
            "scenario_key": data.scenario_key, "agent_version": data.agent_version, "label": data.label,
            "recording_path": f"{RECORDINGS_DIR}/{data.audio}", "placeholder_audio": data.placeholder_audio,
            "duration_seconds": duration, "turns": turns,
            "tool_calls": [c.model_dump() for c in data.tool_calls],
        }
        source = f"{RECORDINGS_DIR}/{sidecar.name}"
        row = session.scalars(
            select(ScenarioRecording).where(
                ScenarioRecording.organization_id == org_id, ScenarioRecording.source_file == source
            )
        ).first()
        if row is None:
            session.add(ScenarioRecording(organization_id=org_id, source_file=source, created_at=now, **fields))
            imported += 1
        else:
            for key, value in fields.items():
                setattr(row, key, value)
            updated += 1
    session.commit()
    return ImportResult(imported=imported, updated=updated, problems=problems)


def list_recordings(session: Session, org_id: int) -> list[ScenarioRecording]:
    return list(
        session.scalars(
            select(ScenarioRecording)
            .where(ScenarioRecording.organization_id == org_id)
            .order_by(ScenarioRecording.scenario_key, ScenarioRecording.agent_version, ScenarioRecording.id)
        )
    )


def pick_recording(
    session: Session, org_id: int, scenario_key: str, agent_version: str, trial: int
) -> ScenarioRecording | None:
    """The recording for this trial: the takes of a scenario and agent version are used in turn."""
    takes = list(
        session.scalars(
            select(ScenarioRecording)
            .where(
                ScenarioRecording.organization_id == org_id, ScenarioRecording.scenario_key == scenario_key,
                ScenarioRecording.agent_version == agent_version,
            )
            .order_by(ScenarioRecording.id)
        )
    )
    return takes[(trial - 1) % len(takes)] if takes else None


def recording_to_conversation(
    rec: ScenarioRecording, scenario: Scenario, scenario_id: str, call_id: str
) -> Conversation:
    """The recorded call as a Conversation. The sidecar's turns are used when given; otherwise the audio is
    transcribed, as a production recording would be."""
    turns = tuple(
        Turn(index=i + 1, speaker=Speaker(t["speaker"]), text=t["text"], start=t["start"], end=t["end"])
        for i, t in enumerate(rec.turns or [])
    )
    conversation = Conversation(
        call_id=call_id, source=Source.SIMULATED, audio_path=rec.recording_path,
        duration_seconds=rec.duration_seconds, turns=turns, agent_version=rec.agent_version,
        scenario_id=scenario_id, expected_tool_calls=scenario.expected_tool_calls,
        forbidden_tool_calls=scenario.forbidden_tool_calls, tools_observed=True,
        tool_calls=tuple(
            ToolCall(name=c["name"], arguments=dict(c.get("arguments") or {}), result=None, at=c.get("at"))
            for c in rec.tool_calls
        ),
    )
    if not turns:
        conversation = transcribe(conversation, get_settings().asr_provider)
        conversation = replace(conversation, call_id=call_id)
    return conversation


DEMO_GOOD = "demo-good"
DEMO_FLAWED = "demo-flawed"


def write_demo_recordings(directory: Path, scenarios: list[dict[str, Any]]) -> int:
    """Two takes per scenario as tone files with sidecars: one where the agent does what is required, one
    where it slips. The audio is placeholder tones, so only the mock judge may grade it. Returns how many
    were written; existing files are left alone."""
    directory.mkdir(parents=True, exist_ok=True)
    written = 0
    for item in scenarios:
        scenario = Scenario(
            key=item["key"], title=item["title"], persona=item["persona"], goal=item["goal"],
            user_script=tuple(item["user_script"]),
            expected_tool_calls=tuple(
                ExpectedToolCall(t["name"], dict(t.get("arguments") or {})) for t in item["expected_tool_calls"]
            ),
            forbidden_tool_calls=tuple(item["forbidden_tool_calls"]),
        )
        good = [(e.name, dict(e.arguments)) for e in scenario.expected_tool_calls]
        flawed = list(good)
        if scenario.forbidden_tool_calls:
            flawed.append((scenario.forbidden_tool_calls[0], {}))
        elif flawed and flawed[0][1]:
            flawed[0] = (flawed[0][0], _mutate(flawed[0][1]))
        else:
            flawed = []
        for version, label, plan in (
            (DEMO_GOOD, "Handled correctly", good), (DEMO_FLAWED, "Slipped on the key step", flawed),
        ):
            stem = f"{scenario.key}__{version}"
            sidecar = directory / f"{stem}.json"
            if sidecar.exists():
                continue
            digest = _digest(version, scenario.key)
            output = render_call(scenario, "", version, plan, digest, 0.6 if version == DEMO_GOOD else 1.4)
            convo = output.conversation
            write_tone_wav(directory / f"{stem}.wav", output.audio_seconds)
            sidecar.write_text(json.dumps({
                "scenario_key": scenario.key, "agent_version": version, "label": label, "audio": f"{stem}.wav",
                "placeholder_audio": True, "duration_seconds": convo.duration_seconds,
                "turns": [
                    {"speaker": t.speaker.value, "text": t.text, "start": t.start, "end": t.end} for t in convo.turns
                ],
                "tool_calls": [{"name": c.name, "arguments": c.arguments, "at": c.at} for c in convo.tool_calls],
            }, indent=2))
            written += 1
    return written
