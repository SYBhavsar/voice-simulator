"""A bad phone line for a live call: the caller's audio, damaged on its way to the agent.

The live simulator sends the caller's voice to the agent in 20 ms frames of PCM16 mono at 24 kHz. A
``LineConditioner`` takes each frame and returns what the agent hears, using the same 0-3 levels as the generated
calls (see ``app/simulation/conditions.py``): phone-quality audio, a second speaker, noise, dropped frames, added
latency and jitter. The processing is real signal work on the audio, and every random choice comes from the seed, so
the same call damages the same way.

Noise and the second speaker are set against the caller's speech: the level is the running RMS of the frames that
carry speech. Before the caller has said anything, ``FALLBACK_LEVEL`` stands in for it.
"""

from __future__ import annotations

import array
import math
import random
from collections import deque
from operator import mul

from app.simulation import ambient
from app.simulation.conditions import (
    FRAME_LOSS,
    JITTER_SECONDS,
    LATENCY_SECONDS,
    NOISE_SNR_DB,
    SECOND_SPEAKER_SHARE,
    LineConditions,
)

RATE = 24000
FRAME_SAMPLES = RATE // 50  # 20 ms
FRAME_BYTES = FRAME_SAMPLES * 2
FRAMES_PER_SECOND = 50

PHONE_CUTOFF_HZ = 3400.0
PHONE_TAPS = 31
SPEECH_RMS = 100.0  # a frame quieter than this carries no speech
FALLBACK_LEVEL = 3000.0
LOSS_BLOCK = 100  # frames; each block drops exactly its share, at random places
SECOND_SPEAKER_HZ = (520.0, 730.0)


def _phone_taps() -> list[float]:
    """A Hamming-windowed low-pass at the top of the phone band, with unit gain at DC."""
    middle = (PHONE_TAPS - 1) / 2
    cutoff = PHONE_CUTOFF_HZ / RATE
    taps = []
    for n in range(PHONE_TAPS):
        x = n - middle
        ideal = 2 * cutoff if x == 0 else math.sin(2 * math.pi * cutoff * x) / (math.pi * x)
        taps.append(ideal * (0.54 - 0.46 * math.cos(2 * math.pi * n / (PHONE_TAPS - 1))))
    total = sum(taps)
    return [t / total for t in taps]


def _rms(samples: list[int]) -> float:
    return math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0


def _clip(value: float) -> int:
    return max(-32768, min(32767, int(value)))


class LineConditioner:
    """Damage the caller's frames as the line's conditions say; ``push`` one frame in, get the frames out now."""

    def __init__(self, conditions: LineConditions, seed: int) -> None:
        self._conditions = conditions
        self._rng = random.Random(f"{seed}:line")
        self._taps = _phone_taps()
        self._history = [0] * (PHONE_TAPS - 1)
        self._speech_energy = 0.0
        self._speech_samples = 0
        self._tick = 0  # frames pushed so far
        self._lost: set[int] = set()
        self._queue: deque[tuple[int, bytes]] = deque()  # (tick it may leave at, frame)
        self._last_due = 0
        self._delay_frames = round(LATENCY_SECONDS[conditions.latency] * FRAMES_PER_SECOND)
        self._jitter_frames = round(JITTER_SECONDS[conditions.jitter] * FRAMES_PER_SECOND)
        self._share_lost = FRAME_LOSS[conditions.codec]
        self._ambient = ambient.unit(conditions.ambient) if conditions.ambient else None
        self._ambient_start = ambient.start_offset(conditions.ambient, seed) if conditions.ambient else 0

    @property
    def is_clean(self) -> bool:
        return self._conditions.audio_clean

    # ── the stages ───────────────────────────────────────────────────────

    def _level(self, samples: list[int]) -> float:
        if _rms(samples) >= SPEECH_RMS:
            self._speech_energy += sum(s * s for s in samples)
            self._speech_samples += len(samples)
        if not self._speech_samples:
            return FALLBACK_LEVEL
        return math.sqrt(self._speech_energy / self._speech_samples)

    def _phone_quality(self, samples: list[int]) -> list[float]:
        extended = self._history + samples
        self._history = extended[-(PHONE_TAPS - 1):]
        return [sum(map(mul, self._taps, extended[n:n + PHONE_TAPS])) for n in range(len(samples))]

    def _dropped(self) -> bool:
        if not self._share_lost:
            return False
        position = self._tick % LOSS_BLOCK
        if position == 0:
            self._lost = set(self._rng.sample(range(LOSS_BLOCK), round(self._share_lost * LOSS_BLOCK)))
        return position in self._lost

    def _damage(self, frame: bytes) -> bytes:
        conditions = self._conditions
        data = array.array("h")
        data.frombytes(frame)
        samples = list(data)
        level = self._level(samples)
        signal = self._phone_quality(samples) if conditions.codec >= 1 else [float(s) for s in samples]
        if conditions.second_speaker:
            amplitude = SECOND_SPEAKER_SHARE[conditions.second_speaker] * level
            base = self._tick * FRAME_SAMPLES
            for n in range(FRAME_SAMPLES):
                t = (base + n) / RATE
                signal[n] += amplitude * sum(math.sin(2 * math.pi * hz * t) for hz in SECOND_SPEAKER_HZ)
        if conditions.noise:
            sigma = level / (10 ** (NOISE_SNR_DB[conditions.noise] / 20))  # type: ignore[operator]
            if self._ambient is None:
                signal = [s + self._rng.gauss(0, sigma) for s in signal]
            else:  # a recorded clip, looped, at the level the SNR asks for
                clip, base = self._ambient, self._ambient_start + self._tick * FRAME_SAMPLES
                signal = [s + sigma * clip[(base + n) % len(clip)] for n, s in enumerate(signal)]
        out = [0] * FRAME_SAMPLES if self._dropped() else [_clip(s) for s in signal]
        return array.array("h", out).tobytes()

    # ── the line ─────────────────────────────────────────────────────────

    def push(self, frame: bytes) -> list[bytes]:
        """One 20 ms frame goes in. Returns the frames that leave the line now (none while held back)."""
        if len(frame) != FRAME_BYTES:
            raise ValueError(f"a line frame is {FRAME_BYTES} bytes (20 ms of PCM16 at {RATE} Hz), got {len(frame)}")
        if self._conditions.audio_clean:
            return [frame]
        damaged = self._damage(frame)
        jitter = self._rng.randint(0, self._jitter_frames) if self._jitter_frames else 0
        # A frame never leaves before the one ahead of it: delays move frames later, they do not reorder them.
        self._last_due = max(self._last_due, self._tick + self._delay_frames + jitter)
        self._queue.append((self._last_due, damaged))
        out = []
        while self._queue and self._queue[0][0] <= self._tick:
            out.append(self._queue.popleft()[1])
        self._tick += 1
        return out

    def flush(self) -> list[bytes]:
        """Everything still held back, in order."""
        out = [frame for _, frame in self._queue]
        self._queue.clear()
        return out
