"""Placeholder audio for simulated calls from the mock simulator: a tone, not speech, so the
recording exists for playback and for the pipeline's file handling."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 16000


def tone_samples(seconds: float) -> list[int]:
    out: list[int] = []
    for second in range(max(1, min(int(math.ceil(seconds)), 60))):
        freq = 200 * (1 + 0.25 * (second % 3))
        for n in range(SAMPLE_RATE):
            envelope = 0.5 * (1 - math.cos(2 * math.pi * n / SAMPLE_RATE))
            out.append(int(6000 * envelope * math.sin(2 * math.pi * freq * n / SAMPLE_RATE)))
    return out


def write_wav(target: Path, samples: list[int]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def write_tone_wav(target: Path, seconds: float) -> None:
    write_wav(target, tone_samples(seconds))
