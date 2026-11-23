"""Replay of a real call against the live agent: the original customer's voice, passed to the agent as it was.

A case promoted from a real call (``replay_mode="strict"``) carries the customer's own clips. Instead of a Gemini
caller, the harness plays those clips to the agent in their original order and words. The timing follows the agent:
a clip starts after the agent's reply has finished and the gap has passed (or after a patience limit when the agent
says nothing), so a slower or faster agent is not talked over.

``ReplayPlan`` decides when each clip starts; it is a pure state machine over the call's clock and the agent's state,
so it needs no sockets. ``load_clips`` and ``clip_frames`` turn the stored clips into the 20 ms frames the agent's
socket takes (PCM16 mono at 24 kHz)."""

from __future__ import annotations

import array
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import av

from app import storage
from app.simulation.base import Scenario, SimulationError

RATE = 24000
FRAME_BYTES = RATE // 50 * 2  # 20 ms of PCM16
PATIENCE_SECONDS = 8.0  # how long to wait for an agent that says nothing before going on
SETTLE_SECONDS = 2.0  # quiet after the agent's last reply before the call is ended


@dataclass(frozen=True)
class ReplayClip:
    text: str
    start: float  # when the customer spoke in the original call
    end: float
    pcm: bytes  # mono PCM16 at 24 kHz, the customer's voice untouched

    @property
    def seconds(self) -> float:
        return len(self.pcm) / 2 / RATE


def is_replay(scenario: Scenario) -> bool:
    """A strict case with the customer's clips is replayed; any other case is played by the Gemini caller."""
    return scenario.replay_mode == "strict" and bool(scenario.customer_turns)


def _decode(path: str) -> bytes:
    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    samples = array.array("h")
    with av.open(path) as container:
        for frame in [*container.decode(container.streams.audio[0]), None]:
            for out in resampler.resample(frame):
                samples.frombytes(bytes(out.planes[0])[: out.samples * 2])
    return samples.tobytes()


def load_clips(customer_turns: Sequence[dict[str, Any]]) -> list[ReplayClip]:
    """The customer's clips in order. A clip that is missing or unreadable stops the replay and is named: a replay
    without the original voice is not a replay."""
    clips: list[ReplayClip] = []
    for number, turn in enumerate(customer_turns, start=1):
        name = turn.get("clip")
        if not name:
            raise SimulationError(f"customer turn {number} has no recorded clip, so it cannot be replayed")
        path = storage.real_clip(str(name))
        if path is None:
            raise SimulationError(f"the customer's clip {name} is missing from the real calls folder")
        try:
            pcm = _decode(str(path))
        except Exception as exc:  # noqa: BLE001 - any decoding failure means the clip cannot be played
            raise SimulationError(f"the customer's clip {name} could not be read: {exc}") from exc
        if not pcm:
            raise SimulationError(f"the customer's clip {name} is empty")
        clips.append(ReplayClip(
            text=str(turn.get("text", "")), start=float(turn.get("start", 0.0)),
            end=float(turn.get("end", 0.0)), pcm=pcm,
        ))
    return clips


def clip_frames(clip: ReplayClip) -> list[bytes]:
    """The clip as 20 ms frames, the last one padded with silence."""
    pcm = clip.pcm
    return [pcm[at:at + FRAME_BYTES].ljust(FRAME_BYTES, b"\0") for at in range(0, len(pcm), FRAME_BYTES)]


class ReplayPlan:
    """When each clip starts, given the call's clock and the agent: ``agent_turn`` is the index of the agent turn that
    is playing or last played (-1 before the agent has spoken, 0 for its greeting) and ``agent_play_end`` is when the
    agent's audio so far finishes."""

    def __init__(
        self, clips: Sequence[ReplayClip], gap: float,
        patience: float = PATIENCE_SECONDS, settle: float = SETTLE_SECONDS,
    ) -> None:
        self._clips = list(clips)
        self._gap = gap
        self._patience = patience
        self._settle = settle
        self._next = 0
        self._clip_end = 0.0  # when the clip that started last finishes playing
        self._turn_at_start = -1  # the agent turn that was current when it started

    def next_due(self, now: float, agent_turn: int, agent_play_end: float) -> int | None:
        """The index of the clip to start now, or None."""
        if self._next >= len(self._clips):
            return None
        if self._next == 0:
            ready = now >= self._patience if agent_turn < 0 else now >= agent_play_end + self._gap
        else:
            if now < self._clip_end:  # never over the clip that is playing
                return None
            if agent_turn > self._turn_at_start:  # the agent has answered: wait for it to finish
                ready = now >= agent_play_end + self._gap
            else:
                ready = now >= self._clip_end + self._patience
        return self._next if ready else None

    def started(self, index: int, now: float, agent_turn: int | None = None) -> None:
        """The harness started clip ``index`` at ``now``. Without ``agent_turn`` one agent turn is assumed to precede
        each clip (the greeting, then one reply to each clip)."""
        self._next = index + 1
        self._clip_end = now + self._clips[index].seconds
        self._turn_at_start = index if agent_turn is None else agent_turn

    def finished(self, now: float, agent_turn: int, agent_play_end: float) -> bool:
        """Every clip has been played and the agent has answered the last one (or had its patience)."""
        if self._next < len(self._clips):
            return False
        if agent_turn > self._turn_at_start:
            return now >= max(self._clip_end, agent_play_end + self._settle)
        return now >= self._clip_end + self._patience
