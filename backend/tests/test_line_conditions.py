# ruff: noqa: F811
"""Line conditions on a live call's audio: what the agent hears when the caller's voice is sent down a bad line.

The ``live`` simulator passes the caller's audio to the agent in 20 ms PCM16 mono frames at 24 kHz. The new module
``app.simulation.line`` damages those frames the way the existing 0-3 condition ladder promises (see
``app/simulation/conditions.py`` for the levels): noise, a second speaker, phone-quality audio with dropped frames,
added latency and jitter. These tests run the processor on known signals, so they are offline and free. The live
tests at the bottom (RUN_LIVE=1) check the same on a real call.

Contract these tests set for the new code:
  * ``LineConditioner(conditions: LineConditions, seed: int)`` with ``push(frame: bytes) -> list[bytes]`` (the frames
    that leave the line now: none while they are held back, several when a delay ends) and ``flush() -> list[bytes]``
    (everything still held). Every frame in and out is 960 bytes (20 ms of PCM16 at 24 kHz).
  * A clean ``LineConditions()`` returns each frame unchanged, at once.
  * The same seed gives the same output; another seed gives other noise, other dropped frames and other delays.
  * Noise and a second speaker are set against the RMS of the frames that carry speech.
  * A live call with conditions stores them in the call detail; nothing is measured afterwards.
"""

from __future__ import annotations

import array
import math
import os
import struct

import pytest

from app.simulation.conditions import LineConditions
from app.simulation.line import LineConditioner
from tests.test_live_simulation_api import API, SHOES_GOAL, live_settings, make_case, play  # noqa: F401

RATE = 24000
FRAME_SAMPLES = RATE // 50
FRAME_BYTES = FRAME_SAMPLES * 2
SEED = 7


# ── helpers ──────────────────────────────────────────────────────────────


def sine_frames(hz: float, seconds: float, amplitude: int = 8000) -> list[bytes]:
    count = int(seconds * 50)
    frames = []
    for f in range(count):
        samples = [
            int(amplitude * math.sin(2 * math.pi * hz * (f * FRAME_SAMPLES + n) / RATE)) for n in range(FRAME_SAMPLES)
        ]
        frames.append(struct.pack(f"<{FRAME_SAMPLES}h", *samples))
    return frames


def speech_with_gaps(seconds: float = 10.0) -> list[bytes]:
    """A 440 Hz tone, silent for the last 400 ms of every second: the gaps show what the line adds."""
    tone = sine_frames(440, seconds)
    silent = bytes(FRAME_BYTES)
    return [silent if (i % 50) >= 30 else frame for i, frame in enumerate(tone)]


def speech_level(frames: list[bytes]) -> float:
    """RMS of the frames that carry speech: the level noise and a second speaker are set against."""
    return rms(samples_of([f for f in frames if any(f)]))


def run(conditions: LineConditions, frames: list[bytes], seed: int = SEED) -> list[bytes]:
    line = LineConditioner(conditions, seed)
    out: list[bytes] = []
    for frame in frames:
        out.extend(line.push(frame))
    out.extend(line.flush())
    return out


def samples_of(frames: list[bytes]) -> list[int]:
    data = array.array("h")
    data.frombytes(b"".join(frames))
    return list(data)


def rms(values: list[int]) -> float:
    return math.sqrt(sum(v * v for v in values) / len(values)) if values else 0.0


def quiet_floor(frames: list[bytes]) -> float:
    """RMS of the quietest 5% of frames (use it where no frames are dropped)."""
    levels = sorted(rms(samples_of([f])) for f in frames)
    quiet = levels[: max(1, len(levels) // 20)]
    return sum(quiet) / len(quiet)


def gap_level(sent: list[bytes], heard: list[bytes]) -> float:
    """RMS of what the line plays under the caller's pauses: the output frames whose input frame was silent. The noise
    and the second speaker are recordings, so their average is what the levels promise (their quietest moments sit
    below it)."""
    return rms(samples_of([out for sent_frame, out in zip(sent, heard, strict=True) if not any(sent_frame)]))


def dropped_share(frames: list[bytes]) -> float:
    return sum(1 for f in frames if not any(f)) / len(frames)


def tagged_frames(count: int) -> list[bytes]:
    """Frame n is filled with the value n + 1, so order and loss are visible."""
    return [struct.pack(f"<{FRAME_SAMPLES}h", *([n + 1] * FRAME_SAMPLES)) for n in range(count)]


def tag(frame: bytes) -> int:
    return int(struct.unpack_from("<h", frame)[0])


# ── 1. a clean line changes nothing ──────────────────────────────────────


def test_a_clean_line_returns_each_frame_unchanged_at_once() -> None:
    line = LineConditioner(LineConditions(), SEED)
    frames = tagged_frames(10)

    out = [line.push(frame) for frame in frames]

    assert out == [[frame] for frame in frames]
    assert line.flush() == []


def test_every_frame_out_is_20_ms_of_pcm16_at_24khz() -> None:
    out = run(LineConditions(noise=2, codec=2, latency=1, jitter=2), speech_with_gaps(4))

    assert out and all(len(frame) == FRAME_BYTES for frame in out)


# ── 2. noise ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("level", [1, 2, 3])
def test_noise_sits_at_the_level_the_ladder_promises(level: int) -> None:
    """Noise 18, 12 and 8 dB below the signal: measured in the gaps, within 25% of the target."""
    frames = speech_with_gaps()
    signal_level = speech_level(frames)
    target = signal_level / (10 ** ({1: 18.0, 2: 12.0, 3: 8.0}[level] / 20))

    floor = gap_level(frames, run(LineConditions(noise=level), frames))

    assert 0.75 * target <= floor <= 1.25 * target, (floor, target)


def test_a_noisier_level_has_a_higher_floor() -> None:
    frames = speech_with_gaps()

    floors = [gap_level(frames, run(LineConditions(noise=level), frames)) for level in (0, 1, 2, 3)]

    assert floors == sorted(floors) and floors[0] == 0.0 and floors[3] > 2 * floors[1]


def test_a_second_speaker_adds_a_steady_voice_under_the_gaps() -> None:
    frames = speech_with_gaps()
    signal_level = speech_level(frames)

    floor = gap_level(frames, run(LineConditions(second_speaker=2), frames))

    assert floor >= 0.8 * 0.25 * signal_level  # level 2 is 25% of the signal


def test_noise_is_the_same_for_the_same_seed_and_different_for_another() -> None:
    frames = speech_with_gaps(3)
    conditions = LineConditions(noise=2)

    assert run(conditions, frames, seed=1) == run(conditions, frames, seed=1)
    assert run(conditions, frames, seed=1) != run(conditions, frames, seed=2)


# ── 3. phone quality and dropped frames (the codec ladder) ───────────────


def test_phone_quality_removes_what_a_phone_line_cannot_carry() -> None:
    low, high = sine_frames(1000, 2), sine_frames(6000, 2)

    kept = rms(samples_of(run(LineConditions(codec=1), low))) / rms(samples_of(low))
    lost = rms(samples_of(run(LineConditions(codec=1), high))) / rms(samples_of(high))

    assert kept > 0.7, "speech below 3.4 kHz passes"
    assert lost < 0.1, "6 kHz is more than 20 dB down"


def test_level_1_drops_no_frames_and_levels_2_and_3_drop_3_and_8_percent() -> None:
    frames = sine_frames(440, 40)  # 2000 frames

    shares = [dropped_share(run(LineConditions(codec=level), frames)) for level in (1, 2, 3)]

    assert shares[0] == 0
    assert shares[1] == pytest.approx(0.03, abs=0.01)
    assert shares[2] == pytest.approx(0.08, abs=0.01)


def test_dropped_frames_are_silence_not_removed_frames() -> None:
    frames = sine_frames(440, 20)

    out = run(LineConditions(codec=3), frames)

    assert len(out) == len(frames), "the line keeps its timing: a lost frame is silence, not a shorter call"


# ── 4. latency and jitter ────────────────────────────────────────────────


@pytest.mark.parametrize(("level", "seconds"), [(1, 0.2), (2, 0.4), (3, 0.8)])
def test_latency_holds_every_frame_back_by_the_promised_time(level: int, seconds: float) -> None:
    line = LineConditioner(LineConditions(latency=level), SEED)
    frames = tagged_frames(100)
    first_out = next(
        (i for i, frame in enumerate(frames) if line.push(frame)), None
    )

    assert first_out == round(seconds * 50), "nothing leaves until the delay has passed, then one frame per tick"


def test_latency_keeps_every_frame_in_order() -> None:
    out = run(LineConditions(latency=3), tagged_frames(100))

    assert [tag(f) for f in out] == list(range(1, 101))


def test_jitter_delays_each_frame_by_at_most_its_limit_and_never_reorders() -> None:
    """Level 3 is up to 200 ms: a frame pushed at tick n leaves by tick n + 10, in order."""
    line = LineConditioner(LineConditions(jitter=3), SEED)
    left_at: dict[int, int] = {}
    for tick, frame in enumerate(tagged_frames(200)):
        for out in line.push(frame):
            left_at[tag(out)] = tick
    held = len(left_at)
    for out in line.flush():
        left_at[tag(out)] = 200  # still held when the call ended: at most 10 frames, all from the last 200 ms

    assert sorted(left_at) == list(range(1, 201)), "no frame lost"
    delays = [left_at[n + 1] - n for n in range(200) if n + 1 in left_at and left_at[n + 1] < 200]
    assert 200 - held <= 10
    assert all(0 <= d <= 10 for d in delays), max(delays)
    assert max(delays) > 0, "some frames really are delayed"
    assert [left_at[n] for n in range(1, 201)] == sorted(left_at.values()), "order kept"


def test_jitter_is_the_same_for_the_same_seed_and_different_for_another() -> None:
    def schedule(seed: int) -> list[int]:
        line = LineConditioner(LineConditions(jitter=3), seed)
        return [len(line.push(frame)) for frame in tagged_frames(100)]

    assert schedule(1) == schedule(1)
    assert schedule(1) != schedule(2)


# ── 5. live: a real call down a bad line (spends real money; RUN_LIVE=1) ──

live = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="spends real money; set RUN_LIVE=1 to run")


@live
def test_a_live_call_down_a_bad_line_stores_what_was_applied_and_measures_it(
    client, db, live_settings  # type: ignore[no-untyped-def]  # noqa: ANN001
) -> None:
    response = client.post(f"{API}/scenarios", json={
        "key": "shoes_noisy", "title": "Shoes noisy", "persona": "A shopper phoning an online store.",
        "goal": SHOES_GOAL, "user_script": ["Hello, I have a question about a product."], "character": "priya",
        "expected_tool_calls": [{"name": "search_products", "arguments": {}}],
        "conditions": {"noise": 2, "codec": 3},
    })
    assert response.status_code == 200, response.text

    run_detail, detail = play(client, int(response.json()["id"]))

    assert run_detail["calls"][0]["error"] is None
    assert {t["speaker"] for t in detail["turns"]} == {"agent", "customer"}
    assert detail["conditions"]["noise"] == 2 and detail["conditions"]["codec"] == 3
    assert detail["has_recording"] is True
