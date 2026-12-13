"""A GAF recording keeps one mono track per source. Played or processed as one stream, Customer and Agent are mixed
the way GAF's own call log mixes them, so the agent's voice is heard and nothing shifts in time."""

from __future__ import annotations

import array
import math
from fractions import Fraction
from pathlib import Path

import av
import pytest

from app.audio import flac_for, wav_for

RATE = 24000


def _tone(seconds: float, windows: list[tuple[float, float, float]]) -> array.array[int]:
    """Silence of the given length with a sine of each ``(start, end, hertz)`` window laid over it."""
    out = array.array("h", [0] * int(RATE * seconds))
    for start, end, hertz in windows:
        for i in range(int(RATE * start), int(RATE * end)):
            out[i] = int(12000 * math.sin(2 * math.pi * hertz * i / RATE))
    return out


def _write_mkv(path: Path, tracks: list[tuple[str, array.array[int]]]) -> Path:
    """A Matroska file with one mono FLAC track per ``(title, samples)``, as GAF writes its recordings."""
    with av.open(str(path), "w", format="matroska") as container:
        streams = []
        for title, _ in tracks:
            stream = container.add_stream("flac", rate=RATE, layout="mono")
            stream.metadata["title"] = title
            streams.append(stream)
        for stream, (_, samples) in zip(streams, tracks, strict=True):
            step = 1024
            for at in range(0, len(samples), step):
                chunk = samples[at:at + step]
                frame = av.AudioFrame(format="s16", layout="mono", samples=len(chunk))
                frame.planes[0].update(chunk.tobytes())
                frame.sample_rate = RATE
                frame.pts = at
                frame.time_base = Fraction(1, RATE)
                container.mux(stream.encode(frame))
            container.mux(stream.encode(None))
    return path


def _decode(path: Path) -> tuple[int, array.array[int]]:
    """How many audio streams the file has, and its first one as mono 16-bit samples."""
    with av.open(str(path)) as container:
        count = len(container.streams.audio)
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        out: array.array[int] = array.array("h")
        for frame in container.decode(container.streams.audio[0]):
            for resampled in resampler.resample(frame):
                out.frombytes(bytes(resampled.planes[0])[: resampled.samples * 2])
    return count, out


def _power(samples: array.array[int], start: float, end: float, hertz: float) -> float:
    """How much of ``hertz`` is in the stretch from ``start`` to ``end`` seconds (the Goertzel algorithm)."""
    chunk = samples[int(RATE * start):int(RATE * end)]
    k = 2 * math.cos(2 * math.pi * hertz / RATE)
    s1 = s2 = 0.0
    for v in chunk:
        s1, s2 = v + k * s1 - s2, s1
    return (s1 * s1 + s2 * s2 - k * s1 * s2) / max(1, len(chunk)) ** 2


CUSTOMER_HZ, AGENT_HZ = 440.0, 880.0


@pytest.fixture
def two_tracks(tmp_path: Path) -> Path:
    """The customer says something at 0 to 1 s, the agent at 3 to 4 s, over a 6 s call."""
    return _write_mkv(tmp_path / "call.mkv", [
        ("Customer", _tone(6, [(0, 1, CUSTOMER_HZ)])),
        ("Agent", _tone(6, [(3, 4, AGENT_HZ)])),
    ])


def test_both_voices_are_heard_in_one_stream(two_tracks: Path) -> None:
    streams, mixed = _decode(flac_for(two_tracks))
    assert streams == 1
    assert _power(mixed, 0.1, 0.9, CUSTOMER_HZ) > 1000
    assert _power(mixed, 3.1, 3.9, AGENT_HZ) > 1000


def test_each_voice_stays_where_it_was_said(two_tracks: Path) -> None:
    _, mixed = _decode(flac_for(two_tracks))
    assert _power(mixed, 0.1, 0.9, AGENT_HZ) < 10  # the agent was silent while the customer spoke
    assert _power(mixed, 3.1, 3.9, CUSTOMER_HZ) < 10  # and the customer while the agent spoke


def test_the_mix_is_as_long_as_the_longer_track(tmp_path: Path) -> None:
    path = _write_mkv(tmp_path / "call.mkv", [
        ("Customer", _tone(6, [(0, 1, CUSTOMER_HZ)])),
        ("Agent", _tone(4, [(3, 4, AGENT_HZ)])),
    ])
    _, mixed = _decode(flac_for(path))
    assert len(mixed) / RATE == pytest.approx(6, abs=0.1)
    assert _power(mixed, 3.1, 3.9, AGENT_HZ) > 1000  # the shorter track is not cut short


def test_levels_are_kept_as_recorded(two_tracks: Path) -> None:
    _, mixed = _decode(flac_for(two_tracks))
    alone = _tone(6, [(0, 1, CUSTOMER_HZ)])
    assert _power(mixed, 0.1, 0.9, CUSTOMER_HZ) == pytest.approx(_power(alone, 0.1, 0.9, CUSTOMER_HZ), rel=0.1)


def test_a_single_track_recording_is_used_as_it_is(tmp_path: Path) -> None:
    path = _write_mkv(tmp_path / "old.mkv", [("Recording", _tone(3, [(1, 2, CUSTOMER_HZ)]))])
    streams, samples = _decode(flac_for(path))
    assert streams == 1
    assert len(samples) / RATE == pytest.approx(3, abs=0.1)
    assert _power(samples, 1.1, 1.9, CUSTOMER_HZ) > 1000


def test_the_wav_copy_mixes_both_voices_too(two_tracks: Path) -> None:
    streams, mixed = _decode(wav_for(two_tracks))
    assert streams == 1
    assert _power(mixed, 0.1, 0.9, CUSTOMER_HZ) > 1000
    assert _power(mixed, 3.1, 3.9, AGENT_HZ) > 1000


# ── telling the two voices apart ─────────────────────────────────────────


def test_each_voice_has_its_own_loudness_over_the_call(two_tracks: Path) -> None:
    from app.audio import speaker_peaks

    peaks = speaker_peaks(two_tracks, 60)  # six seconds in sixty buckets: ten to a second

    assert peaks is not None
    assert len(peaks.customer) == len(peaks.agent) == 60
    assert peaks.seconds == pytest.approx(6, abs=0.1)
    assert max(peaks.customer[0:10]) > 0.2 and max(peaks.customer[10:]) < 0.02  # the customer spoke in the first second
    assert max(peaks.agent[30:40]) > 0.2 and max(peaks.agent[:30]) < 0.02  # the agent in the fourth


def test_peaks_share_one_timeline_when_a_track_is_shorter(tmp_path: Path) -> None:
    from app.audio import speaker_peaks

    path = _write_mkv(tmp_path / "call.mkv", [
        ("Customer", _tone(6, [(5, 6, CUSTOMER_HZ)])), ("Agent", _tone(4, [(3, 4, AGENT_HZ)])),
    ])

    peaks = speaker_peaks(path, 60)

    assert peaks is not None
    assert len(peaks.agent) == 60 and max(peaks.agent[40:]) == 0.0  # silent once its track has ended
    assert max(peaks.customer[50:]) > 0.2


def test_a_single_mixed_track_cannot_be_told_apart(tmp_path: Path) -> None:
    from app.audio import speaker_peaks

    path = _write_mkv(tmp_path / "old.mkv", [("Recording", _tone(3, [(1, 2, CUSTOMER_HZ)]))])

    assert speaker_peaks(path, 30) is None
