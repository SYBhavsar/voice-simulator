"""The conditions a simulated call can run under, and what each level of them promises.

Each condition is a 0-3 ladder: noise, a second speaker, phone-quality audio with dropped frames, added latency and
jitter, plus caller behaviors. The UI names each level, ``app/simulation/line.py`` applies the audio ones to the
caller's voice on a live call, ``app/simulation/pacing.py`` and ``app/simulation/speed.py`` apply the behaviors, and
every level is then measured on what was sent (``LineConditioner.checks``). All randomness is seeded: the same
scenario, agent version and trial always give the same call."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

LATENCY_SECONDS = (0.0, 0.2, 0.4, 0.8)
JITTER_SECONDS = (0.0, 0.03, 0.08, 0.2)
NOISE_SNR_DB = (None, 18.0, 12.0, 8.0)  # noise this far below the signal
SECOND_SPEAKER_SHARE = (0.0, 0.10, 0.25, 0.50)  # of the signal level
FRAME_LOSS = (0.0, 0.0, 0.03, 0.08)  # share of 20 ms frames dropped
# The recording each level plays (see app/simulation/ambient/README.md): the UI's names for the options.
NOISE_SOUND = (None, "cafe", "street", "busy_office")
SECOND_SPEAKER_SOUND = (None, "tv_behind", "talker_nearby", "others_talking_over")
BEHAVIORS = ("interrupts", "silence", "fast", "slow", "changes")


@dataclass(frozen=True)
class LineConditions:
    noise: int = 0
    second_speaker: int = 0
    codec: int = 0
    latency: int = 0
    jitter: int = 0
    behaviors: tuple[str, ...] = ()
    ambient: str | None = None  # a recorded clip played at the noise level instead of the level's own sound
    both_ways: bool = False  # the caller hears the bad line too

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> LineConditions:
        data = raw or {}
        return cls(
            noise=int(data.get("noise", 0)), second_speaker=int(data.get("second_speaker", 0)),
            codec=int(data.get("codec", 0)), latency=int(data.get("latency", 0)),
            jitter=int(data.get("jitter", 0)), behaviors=tuple(data.get("behaviors", ())),
            ambient=data.get("ambient") or None, both_ways=bool(data.get("both_ways", False)),
        )

    @property
    def is_clean(self) -> bool:
        return self == LineConditions()

    @property
    def audio_clean(self) -> bool:
        """No damage to the audio itself (behaviors and the like change how the caller acts, not the line)."""
        return not (self.noise or self.second_speaker or self.codec or self.latency or self.jitter)


@dataclass(frozen=True)
class ConditionCheck:
    """One condition measured on a call: what the level promised, what was measured, and whether they agree."""

    condition: str
    level: int
    target: float
    measured: float
    unit: str
    ok: bool


def condition_seed(agent_version: str, scenario_key: str, trial: int) -> int:
    digest = hashlib.sha256(f"{agent_version}:{scenario_key}:{trial}".encode()).digest()
    return int.from_bytes(digest[:8], "big")
