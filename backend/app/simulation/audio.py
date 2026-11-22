"""Placeholder audio for simulated calls from the mock simulator: a tone, not speech, so the
recording exists for playback and for the pipeline's file handling."""

from __future__ import annotations

import array
import math
import struct
import wave
from pathlib import Path

import av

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


def load_clip(path: Path) -> list[int]:
    """A recorded clip as mono 16-bit samples at the simulator's rate."""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    out: array.array[int] = array.array("h")
    with av.open(str(path)) as container:
        stream = container.streams.audio[0]
        for frame in container.decode(stream):
            for part in resampler.resample(frame):
                out.extend(array.array("h", bytes(part.planes[0])[: part.samples * 2]))
        for part in resampler.resample(None):
            out.extend(array.array("h", bytes(part.planes[0])[: part.samples * 2]))
    return list(out)


def compose_replay(
    seconds: float, clips: list[tuple[float, list[int]]], agent_windows: list[tuple[float, float]],
    bed: list[int] | None = None,
) -> list[int]:
    """The audio of a replayed call: the customer's real clips at their original times, and a placeholder tone
    wherever the agent speaks. A ``bed`` (the line conditions' noise and tone) replaces the tone and is turned
    down under each clip."""
    total = int(seconds * SAMPLE_RATE)
    out = [0] * total
    if bed is not None:
        for i in range(min(total, len(bed))):
            out[i] = bed[i]
    else:
        for start, end in agent_windows:
            for i in range(max(0, int(start * SAMPLE_RATE)), min(total, int(end * SAMPLE_RATE))):
                out[i] = int(3000 * math.sin(2 * math.pi * 220 * i / SAMPLE_RATE))
    for start, samples in clips:
        first = int(start * SAMPLE_RATE)
        for offset, value in enumerate(samples):
            i = first + offset
            if 0 <= i < total:
                mixed = value + (out[i] * 0.2 if bed is not None else out[i])
                out[i] = max(-32768, min(32767, int(mixed)))
    return out
