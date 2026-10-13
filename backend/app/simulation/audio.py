"""Placeholder audio for simulated calls from the mock simulator: a tone, not speech, so the
recording exists for playback and for the pipeline's file handling."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path


def write_tone_wav(target: Path, seconds: float) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    rate = 16000
    frames = bytearray()
    for second in range(max(1, min(int(math.ceil(seconds)), 60))):
        freq = 200 * (1 + 0.25 * (second % 3))
        for n in range(rate):
            envelope = 0.5 * (1 - math.cos(2 * math.pi * n / rate))
            frames += struct.pack("<h", int(6000 * envelope * math.sin(2 * math.pi * freq * n / rate)))
    with wave.open(str(target), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(frames))
