"""A bad phone line for a live call: the caller's audio, damaged on its way to the agent.

The live simulator sends the caller's voice to the agent in 20 ms frames of PCM16 mono at 24 kHz. A
``LineConditioner`` takes each frame and returns what the agent hears, using the same 0-3 levels as the generated
calls (see ``app/simulation/conditions.py``): phone-quality audio, a second speaker, noise, dropped frames, added
latency and jitter. The processing is real signal work on the audio, and every random choice comes from the seed, so
the same call damages the same way.

Noise and the second speaker are recordings, the ones the UI names (cafe, street, busy office; TV behind, talker nearby,
others talking over), looped and mixed at a level set against the caller's speech: the running RMS of the frames that
carry speech. Before the caller has said anything, ``FALLBACK_LEVEL`` stands in for it.

Every level is also measured on what was sent (``LineConditioner.checks``): the sound under the caller's pauses, the
share of frames dropped, and the delay each frame really had.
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
    NOISE_SOUND,
    SECOND_SPEAKER_SHARE,
    SECOND_SPEAKER_SOUND,
    ConditionCheck,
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
LEVEL_TOLERANCE = 0.25  # the sound under a pause may be this far from its target (noise), as a share of it
SECOND_FLOOR = 0.8  # and a second speaker must be at least this share of its target
DELAY_TOLERANCE_SECONDS = 0.02
LOSS_TOLERANCE = 0.01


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
        # Whole frames, rounded down: the line never holds a frame longer than the level says.
        self._jitter_frames = int(JITTER_SECONDS[conditions.jitter] * FRAMES_PER_SECOND + 1e-9)
        self._share_lost = FRAME_LOSS[conditions.codec]
        noise_name = (conditions.ambient or NOISE_SOUND[conditions.noise]) if conditions.noise else None
        second_name = SECOND_SPEAKER_SOUND[conditions.second_speaker] if conditions.second_speaker else None
        self._noise = ambient.unit(noise_name) if noise_name else None
        self._noise_start = ambient.start_offset(noise_name, seed) if noise_name else 0
        self._second = ambient.unit(second_name) if second_name else None
        self._second_start = ambient.start_offset(second_name, seed) if second_name else 0
        # What was measured, as frames go by (see ``checks``).
        self._silent_frames = 0  # caller-silent frames after the caller had spoken: where the line's own sound shows
        self._expected_energy = 0.0  # what those frames should hold: the noise and the second speaker together
        self._second_energy = 0.0  # ... and the second speaker alone
        self._heard_energy = 0.0  # what they held when sent
        self._dropped_frames = 0
        self._applied: list[int] = []  # frames each frame was held back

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
        base = self._tick * FRAME_SAMPLES
        second_amplitude = SECOND_SPEAKER_SHARE[conditions.second_speaker] * level
        sigma = level / (10 ** (NOISE_SNR_DB[conditions.noise] / 20)) if conditions.noise else 0.0  # type: ignore[operator]
        if self._second is not None:  # a recording of speech, looped, at its share of the caller's level
            clip, at = self._second, self._second_start + base
            signal = [s + second_amplitude * clip[(at + n) % len(clip)] for n, s in enumerate(signal)]
        if self._noise is not None:  # a recording, looped, at the level the SNR asks for
            clip, at = self._noise, self._noise_start + base
            signal = [s + sigma * clip[(at + n) % len(clip)] for n, s in enumerate(signal)]
        dropped = self._dropped()
        out = [0] * FRAME_SAMPLES if dropped else [_clip(s) for s in signal]
        self._dropped_frames += dropped
        if not dropped and self._speech_samples and _rms(samples) < SPEECH_RMS:  # the caller paused: the line is heard
            self._silent_frames += 1
            self._expected_energy += sigma * sigma + second_amplitude * second_amplitude
            self._second_energy += second_amplitude * second_amplitude
            self._heard_energy += _rms(out) ** 2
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
        self._applied.append(self._last_due - self._tick)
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

    # ── measuring ────────────────────────────────────────────────────────

    def checks(self) -> tuple[ConditionCheck, ...]:
        """Each condition that is switched on, measured on the frames sent and compared with what its level promises.

        The sound a level adds is measured where nothing else is: the frames in which the caller was silent. A call
        in which the caller never paused cannot show it, and says so (``ok`` False) instead of passing."""
        conditions = self._conditions
        found: list[ConditionCheck] = []
        frames = self._silent_frames
        heard = math.sqrt(self._heard_energy / frames) if frames else 0.0
        if conditions.noise:
            target = math.sqrt(self._expected_energy / frames) if frames else 0.0
            found.append(ConditionCheck(
                "noise", conditions.noise, round(target, 1), round(heard, 1), "rms",
                bool(frames) and (1 - LEVEL_TOLERANCE) * target <= heard <= (1 + LEVEL_TOLERANCE) * target,
            ))
        if conditions.second_speaker:
            target = math.sqrt(self._second_energy / frames) if frames else 0.0
            found.append(ConditionCheck(
                "second_speaker", conditions.second_speaker, round(target, 1), round(heard, 1), "rms",
                bool(frames) and heard >= SECOND_FLOOR * target,
            ))
        if conditions.codec:
            target = FRAME_LOSS[conditions.codec]
            measured = self._dropped_frames / self._tick if self._tick else 0.0
            found.append(ConditionCheck(
                "codec", conditions.codec, target, round(measured, 3), "ratio",
                bool(self._tick) and abs(measured - target) <= LOSS_TOLERANCE,
            ))
        if conditions.latency:
            target = LATENCY_SECONDS[conditions.latency]
            measured = min(self._applied) / FRAMES_PER_SECOND if self._applied else 0.0
            found.append(ConditionCheck(
                "latency", conditions.latency, target, round(measured, 3), "seconds",
                bool(self._applied) and abs(measured - target) <= DELAY_TOLERANCE_SECONDS,
            ))
        if conditions.jitter:
            target = JITTER_SECONDS[conditions.jitter]
            measured = max((d - self._delay_frames for d in self._applied), default=0) / FRAMES_PER_SECOND
            found.append(ConditionCheck(
                "jitter", conditions.jitter, target, round(measured, 3), "seconds", 0 < measured <= target + 0.001
            ))
        return tuple(found)
