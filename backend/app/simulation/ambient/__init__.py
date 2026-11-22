"""Recorded ambient noise for a simulated call: real clips that loop for as long as the call lasts.

The clips live next to this file as mono 24 kHz WAVs (see ``README.md`` for their source). A call starts the clip at a
seeded place, so the same call always hears the same sound, and the clip is scaled so that the whole of it has the
RMS the noise level asks for."""

from __future__ import annotations

import array
import hashlib
import wave
from functools import lru_cache
from pathlib import Path

RATE = 24000
_DIR = Path(__file__).parent


def available() -> tuple[str, ...]:
    return tuple(sorted(p.stem for p in _DIR.glob("*.wav")))


@lru_cache(maxsize=16)
def load(name: str) -> list[int]:
    """The clip's samples: mono PCM16 at 24 kHz."""
    if name not in available():
        raise ValueError(f"unknown ambient clip {name!r}; choose one of {', '.join(available())}")
    with wave.open(str(_DIR / f"{name}.wav"), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, RATE):
            raise ValueError(f"ambient clip {name!r} must be mono PCM16 at {RATE} Hz")
        samples = array.array("h")
        samples.frombytes(source.readframes(source.getnframes()))
    return list(samples)


@lru_cache(maxsize=16)
def unit(name: str) -> tuple[float, ...]:
    """The clip scaled to an RMS of 1, ready to be multiplied by the noise's level."""
    clip = load(name)
    rms = (sum(s * s for s in clip) / len(clip)) ** 0.5
    return tuple(s / rms for s in clip)


def start_offset(name: str, seed: int) -> int:
    """Where in the clip a call with this seed starts."""
    digest = hashlib.sha256(f"{name}:{seed}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % len(load(name))
