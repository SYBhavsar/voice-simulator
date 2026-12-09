from __future__ import annotations

from dataclasses import replace

from app.simulation.base import Scenario, SimulationError, SimulationOutput, Simulator
from app.simulation.gaf import gaf_simulator
from app.simulation.live import live_simulator
from app.simulation.mock import mock_simulator

_SIMULATORS: dict[str, Simulator] = {"mock": mock_simulator, "live": live_simulator, "gaf": gaf_simulator}


def simulate(
    provider: str, *, scenario: Scenario, scenario_id: str, call_id: str, agent_version: str, trial: int
) -> SimulationOutput:
    run = _SIMULATORS.get(provider)
    if run is None:
        raise SimulationError(f"unknown simulator '{provider}'; use one of {sorted(_SIMULATORS)}")
    output = run(scenario=scenario, scenario_id=scenario_id, agent_version=agent_version, trial=trial)
    return SimulationOutput(
        conversation=replace(output.conversation, call_id=call_id), audio_seconds=output.audio_seconds,
        audio_file=output.audio_file, recorded_by_gaf=output.recorded_by_gaf,
    )
