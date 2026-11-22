"""Realistic conditions injected into a simulated call: noise, a second speaker, poor audio quality, added
latency and jitter on the line, and four ways a caller behaves badly.

Each environment variable is a 0-3 ladder. Injection happens after the agent has played, on the call's turn
timeline and on its rendered samples, and every level is then measured on what was produced, so a call that
misses its target can be flagged. All randomness is seeded: the same scenario, agent version and trial always
give the same call."""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any

from app.conversation import Conversation, Speaker, ToolCall, Turn, Word
from app.simulation.audio import SAMPLE_RATE, tone_samples

FRAME = SAMPLE_RATE // 50  # 20 ms
WORD_SECONDS = 0.35

LATENCY_SECONDS = (0.0, 0.2, 0.4, 0.8)
JITTER_SECONDS = (0.0, 0.03, 0.08, 0.2)
NOISE_SNR_DB = (None, 18.0, 12.0, 8.0)  # noise this far below the signal
SECOND_SPEAKER_SHARE = (0.0, 0.10, 0.25, 0.50)  # of the signal level
FRAME_LOSS = (0.0, 0.0, 0.03, 0.08)  # share of 20 ms frames dropped
BEHAVIORS = ("interrupts", "silence", "fast", "changes")

SILENCE_SECONDS = 1.7
INTERRUPT_OVERLAP_SECONDS = 0.3
FAST_FACTOR = 0.8
CORRECTION = "Actually, I changed my mind about that."


@dataclass(frozen=True)
class LineConditions:
    noise: int = 0
    second_speaker: int = 0
    codec: int = 0
    latency: int = 0
    jitter: int = 0
    behaviors: tuple[str, ...] = ()
    ambient: str | None = None  # a recorded clip mixed in at the noise level instead of synthetic noise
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
    condition: str
    level: int
    target: float
    measured: float
    unit: str
    ok: bool


@dataclass(frozen=True)
class Conditioned:
    conversation: Conversation
    samples: list[int] | None  # None when the call is clean: the plain tone is written as before
    checks: tuple[ConditionCheck, ...]


def condition_seed(agent_version: str, scenario_key: str, trial: int) -> int:
    digest = hashlib.sha256(f"{agent_version}:{scenario_key}:{trial}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


# ── turn timeline ────────────────────────────────────────────────────────


def _shift(turn: Turn, dt: float) -> Turn:
    words = tuple(replace(w, start=round(w.start + dt, 2), end=round(w.end + dt, 2)) for w in turn.words)
    return replace(turn, start=round(turn.start + dt, 2), end=round(turn.end + dt, 2), words=words)


def _fast(turn: Turn) -> Turn:
    duration = (turn.end - turn.start) * FAST_FACTOR
    words = tuple(
        replace(
            w, start=round(turn.start + (w.start - turn.start) * FAST_FACTOR, 2),
            end=round(turn.start + (w.end - turn.start) * FAST_FACTOR, 2),
        )
        for w in turn.words
    )
    return replace(turn, end=round(turn.start + duration, 2), words=words)


def _spoken(index: int, text: str, start: float) -> Turn:
    words, at = [], start
    for token in text.split():
        words.append(Word(text=token, start=round(at, 2), end=round(at + WORD_SECONDS, 2)))
        at += WORD_SECONDS
    return Turn(
        index=index, speaker=Speaker.CUSTOMER, text=text, start=round(start, 2), end=round(at, 2), words=tuple(words)
    )


def apply_behaviors(turns: tuple[Turn, ...], behaviors: tuple[str, ...]) -> tuple[tuple[Turn, ...], list[int | None]]:
    """Reshape the timeline for the caller's behaviors. Also returns, for each resulting turn, which original
    turn it came from (None for an inserted one), so tool calls can follow their turns."""
    items: list[tuple[Turn, int | None]] = [(t, i) for i, t in enumerate(turns)]

    def shift_from(start: int, dt: float) -> None:
        for i in range(start, len(items)):
            items[i] = (_shift(items[i][0], dt), items[i][1])

    def second_customer() -> int | None:
        customers = [i for i, (t, _) in enumerate(items) if t.speaker is Speaker.CUSTOMER]
        return customers[1] if len(customers) > 1 else (customers[-1] if customers else None)

    if "fast" in behaviors:
        shift = 0.0
        for i, (turn, origin) in enumerate(items):
            moved = _shift(turn, shift)
            if turn.speaker is Speaker.CUSTOMER:
                squeezed = _fast(moved)
                shift -= moved.end - squeezed.end
                moved = squeezed
            items[i] = (moved, origin)
    if "changes" in behaviors:
        first = next((i for i, (t, _) in enumerate(items) if t.speaker is Speaker.CUSTOMER), None)
        reply = None
        if first is not None:
            reply = next((i for i in range(first + 1, len(items)) if items[i][0].speaker is Speaker.AGENT), None)
        anchor = reply if reply is not None else len(items) - 1
        if items:
            start = items[anchor][0].end + 0.4
            inserted = _spoken(0, CORRECTION, start)
            shift_from(anchor + 1, inserted.end - inserted.start + 0.4)
            items.insert(anchor + 1, (inserted, None))
    if "silence" in behaviors and (target := second_customer()) is not None:
        shift_from(target, SILENCE_SECONDS)
    if "interrupts" in behaviors and (target := second_customer()) is not None and target > 0:
        gap = items[target][0].start - items[target - 1][0].end
        shift_from(target, -(gap + INTERRUPT_OVERLAP_SECONDS))

    shaped = tuple(replace(t, index=n + 1) for n, (t, _) in enumerate(items))
    return shaped, [origin for _, origin in items]


def _delay_agent_turns(turns: tuple[Turn, ...], delays: list[float]) -> tuple[Turn, ...]:
    """Add each delay to the gap before the matching agent reply (after the opening greeting)."""
    out: list[Turn] = []
    carried, used = 0.0, 0
    for i, turn in enumerate(turns):
        if i > 0 and turn.speaker is Speaker.AGENT:
            carried += delays[used]
            used += 1
        out.append(_shift(turn, carried) if carried else turn)
    return tuple(out)


def _agent_replies(turns: tuple[Turn, ...]) -> int:
    return sum(1 for i, t in enumerate(turns) if i > 0 and t.speaker is Speaker.AGENT)


def inject_latency(turns: tuple[Turn, ...], level: int, seed: int) -> tuple[Turn, ...]:
    if level == 0:
        return turns
    return _delay_agent_turns(turns, [LATENCY_SECONDS[level]] * _agent_replies(turns))


def inject_jitter(turns: tuple[Turn, ...], level: int, seed: int) -> tuple[Turn, ...]:
    if level == 0:
        return turns
    rng = random.Random(f"{seed}:jitter")
    delays = [round(rng.uniform(0, JITTER_SECONDS[level]), 3) for _ in range(_agent_replies(turns))]
    return _delay_agent_turns(turns, delays)


def _agent_gaps(turns: tuple[Turn, ...]) -> list[float]:
    return [turns[i].start - turns[i - 1].end for i in range(1, len(turns)) if turns[i].speaker is Speaker.AGENT]


def _remap_tool_calls(
    calls: tuple[ToolCall, ...], original: tuple[Turn, ...], final: tuple[Turn, ...], origin: list[int | None]
) -> tuple[ToolCall, ...]:
    """Move each tool call with the turn it happened in."""
    out: list[ToolCall] = []
    for call in calls:
        if call.at is None or not original:
            out.append(call)
            continue
        j = max((i for i, t in enumerate(original) if t.start <= call.at), default=0)
        position = next((p for p, o in enumerate(origin) if o == j), None)
        shift = final[position].start - original[j].start if position is not None else 0.0
        out.append(replace(call, at=round(call.at + shift, 2)))
    return tuple(out)


# ── audio ────────────────────────────────────────────────────────────────


@lru_cache(maxsize=8)
def _tone(seconds: float) -> tuple[int, ...]:
    return tuple(tone_samples(seconds))


@lru_cache(maxsize=8)
def _tone_level(seconds: float) -> float:
    return _rms(_tone(seconds))


def _rms(samples: Sequence[int]) -> float:
    return math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0


def _clip(value: float) -> int:
    return max(-32768, min(32767, int(value)))


def render_audio(seconds: float, conditions: LineConditions, seed: int) -> list[int]:
    """The call's recording with the audio conditions applied: the speaker path is filtered for audio quality,
    the room adds a second speaker and noise, then the connection drops frames."""
    signal = list(_tone(seconds))
    level = _tone_level(seconds)
    if conditions.codec >= 1:  # phone quality: a mild low-pass
        signal = [
            (signal[i] + signal[i - 1 if i else 0] + signal[i - 2 if i > 1 else 0]) // 3 for i in range(len(signal))
        ]
    rng = random.Random(f"{seed}:audio")
    mixed = [float(s) for s in signal]
    if conditions.second_speaker:
        amplitude = SECOND_SPEAKER_SHARE[conditions.second_speaker] * level * math.sqrt(2)
        for n in range(len(mixed)):
            t = n / SAMPLE_RATE
            mixed[n] += amplitude * 0.5 * (math.sin(2 * math.pi * 520 * t) + math.sin(2 * math.pi * 730 * t))
    if conditions.noise:
        sigma = level / (10 ** (NOISE_SNR_DB[conditions.noise] / 20))  # type: ignore[operator]
        mixed = [m + rng.gauss(0, sigma) for m in mixed]
    out = [_clip(m) for m in mixed]
    frames = len(out) // FRAME
    for f in rng.sample(range(frames), round(FRAME_LOSS[conditions.codec] * frames)):
        out[f * FRAME:(f + 1) * FRAME] = [0] * FRAME
    return out


def noise_floor(samples: list[int]) -> float:
    """RMS of the quietest 5% of 20 ms frames, ignoring dropped (all-zero) ones."""
    rms = sorted(
        _rms(samples[i:i + FRAME]) for i in range(0, len(samples) - FRAME + 1, FRAME) if any(samples[i:i + FRAME])
    )
    quiet = rms[: max(1, len(rms) // 20)]
    return sum(quiet) / len(quiet) if quiet else 0.0


def dropped_share(samples: list[int]) -> float:
    frames = len(samples) // FRAME
    dropped = sum(1 for i in range(frames) if not any(samples[i * FRAME:(i + 1) * FRAME]))
    return dropped / frames if frames else 0.0


# ── measuring ────────────────────────────────────────────────────────────


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def measure(
    conditions: LineConditions, shaped: tuple[Turn, ...], slowed: tuple[Turn, ...], jittered: tuple[Turn, ...],
    samples: list[int], base_level: float,
) -> tuple[ConditionCheck, ...]:
    """Each condition that is switched on, measured on what was produced and compared with its target."""
    checks: list[ConditionCheck] = []
    if conditions.noise:
        sigma = base_level / (10 ** (NOISE_SNR_DB[conditions.noise] / 20))  # type: ignore[operator]
        second = SECOND_SPEAKER_SHARE[conditions.second_speaker] * base_level
        target = math.hypot(sigma, second)
        measured = noise_floor(samples)
        checks.append(ConditionCheck("noise", conditions.noise, round(target, 1), round(measured, 1), "rms",
                                     0.75 * target <= measured <= 1.25 * target))
    if conditions.second_speaker:
        target = SECOND_SPEAKER_SHARE[conditions.second_speaker] * base_level
        measured = noise_floor(samples)
        checks.append(ConditionCheck("second_speaker", conditions.second_speaker, round(target, 1), round(measured, 1),
                                     "rms", measured >= 0.8 * target))
    if conditions.codec:
        target, measured = FRAME_LOSS[conditions.codec], dropped_share(samples)
        checks.append(ConditionCheck("codec", conditions.codec, target, round(measured, 3), "ratio",
                                     abs(measured - target) <= 0.01))
    if conditions.latency:
        target = LATENCY_SECONDS[conditions.latency]
        measured = _mean([b - a for a, b in zip(_agent_gaps(shaped), _agent_gaps(slowed), strict=True)])
        checks.append(ConditionCheck("latency", conditions.latency, target, round(measured, 3), "seconds",
                                     abs(measured - target) <= 0.02))
    if conditions.jitter:
        target = JITTER_SECONDS[conditions.jitter]
        measured = max((b - a for a, b in zip(_agent_gaps(slowed), _agent_gaps(jittered), strict=True)), default=0.0)
        checks.append(ConditionCheck("jitter", conditions.jitter, target, round(measured, 3), "seconds",
                                     0 < measured <= target + 0.001))
    return tuple(checks)


def apply_conditions(conversation: Conversation, conditions: LineConditions, seed: int) -> Conditioned:
    if conditions.is_clean:
        return Conditioned(conversation, None, ())
    original = conversation.turns
    shaped, origin = apply_behaviors(original, conditions.behaviors)
    slowed = inject_latency(shaped, conditions.latency, seed)
    jittered = inject_jitter(slowed, conditions.jitter, seed)
    duration = round(max((t.end for t in jittered), default=conversation.duration_seconds or 0.0), 2)
    samples = render_audio(duration, conditions, seed)
    base_level = _tone_level(duration)
    changed = replace(
        conversation, turns=jittered, duration_seconds=duration,
        tool_calls=_remap_tool_calls(conversation.tool_calls, original, jittered, origin),
    )
    return Conditioned(changed, samples, measure(conditions, shaped, slowed, jittered, samples, base_level))
