"""Make recordings readable by what reads audio.

Real call dumps are Matroska (.mkv) files holding FLAC. Today's GAF recordings keep one mono track per source, found
by title ("Customer", "Agent", and "Customer processed" when noise cancellation ran), never mixed. A reader that
needs one stream of audio gets "Customer" and "Agent" mixed, exactly as GAF's own call log plays them:
``amix=inputs=2:duration=longest:normalize=0`` (recorded levels, as long as the longer track). Earlier recordings hold
a single, already-mixed track, which is used as it is. The judges and the speech-to-text take FLAC but not that
container (OpenAI takes only wav or mp3), and a browser cannot play it. So readers get an unwrapped copy, cached
under ``storage/converted/``; the original is never touched. The FLAC inside is copied across as it is (no
re-encoding), and any other audio codec is decoded and encoded again. Everything else is used as it is."""

from __future__ import annotations

import array
import hashlib
import math
import os
from collections.abc import Callable
from pathlib import Path

import av

from app.config import get_settings

CONTAINERS = {".mkv", ".mka"}  # Matroska: not accepted by the judges or the speech-to-text
CUSTOMER_TRACK, AGENT_TRACK = "Customer", "Agent"
# Bump when what a conversion contains changes, so copies cached under the old content are not served again.
CONVERSION_VERSION = "2"


class AudioError(Exception):
    """The recording's audio could not be read."""


def flac_for(source: Path) -> Path:
    """The file to hand to the judge, the speech-to-text or the browser: the source, or a FLAC copy of it."""
    if source.suffix.lower() not in CONTAINERS:
        return source
    return _cached(source, "flac", _write_flac)


def wav_for(source: Path) -> Path:
    """A WAV copy, for OpenAI, which takes only wav or mp3; a wav file is returned as it is."""
    if source.suffix.lower() == ".wav":
        return source
    return _cached(source, "wav", _write_wav)


def _cached(source: Path, kind: str, write: Callable[[Path, Path], None]) -> Path:
    stat = source.stat()
    key = hashlib.sha256(
        f"{source.resolve()}:{stat.st_mtime_ns}:{stat.st_size}:{kind}:{CONVERSION_VERSION}".encode()
    ).hexdigest()[:32]
    target = get_settings().storage_dir / "converted" / f"{key}.{kind}"
    if target.is_file():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{key}.{os.getpid()}.part")  # written whole, then moved: readers never see half a file
    try:
        write(source, partial)
        os.replace(partial, target)
    except Exception as exc:
        partial.unlink(missing_ok=True)
        raise AudioError(f"could not read audio from the recording ({source.name}): {exc}") from exc
    return target


def _per_source_tracks(src: av.container.InputContainer) -> list[av.audio.stream.AudioStream] | None:
    """The "Customer" and "Agent" tracks of a per-source recording, or None for one that holds a single mixed track."""
    by_title = {stream.metadata.get("title"): stream for stream in src.streams.audio}
    if CUSTOMER_TRACK in by_title and AGENT_TRACK in by_title:
        return [by_title[CUSTOMER_TRACK], by_title[AGENT_TRACK]]
    return None


def _mix(
    src: av.container.InputContainer, tracks: list[av.audio.stream.AudioStream], dst: av.container.OutputContainer,
    codec: str,
) -> None:
    """Write the tracks, mixed as GAF's call log mixes them, as one mono stream. Packets are fed to the filter as they
    are read, in file order, so a long call is never held in memory whole."""
    rate = tracks[0].rate
    out = dst.add_stream(codec, rate=rate, layout="mono")
    if not isinstance(out, av.audio.stream.AudioStream):
        raise AudioError(f"cannot write {codec} audio")
    graph = av.filter.Graph()
    feeds = {track.index: graph.add_abuffer(template=track) for track in tracks}
    mixer = graph.add("amix", f"inputs={len(tracks)}:duration=longest:normalize=0")
    sink = graph.add("abuffersink")
    for n, track in enumerate(tracks):
        feeds[track.index].link_to(mixer, 0, n)
    mixer.link_to(sink)
    graph.configure()
    resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)

    def drain() -> None:
        while True:
            try:
                frame = sink.pull()
            except (av.error.BlockingIOError, av.error.EOFError):
                return
            if not isinstance(frame, av.AudioFrame):
                continue
            for resampled in resampler.resample(frame):
                dst.mux(out.encode(resampled))

    for packet in src.demux(*tracks):
        for decoded in packet.decode():
            if isinstance(decoded, av.AudioFrame):
                feeds[packet.stream.index].push(decoded)
        drain()
    for feed in feeds.values():
        feed.push(None)
    drain()
    for resampled in resampler.resample(None):
        dst.mux(out.encode(resampled))
    dst.mux(out.encode(None))


def _write_flac(source: Path, target: Path) -> None:
    with av.open(str(source)) as src, av.open(str(target), "w", format="flac") as dst:
        tracks = _per_source_tracks(src)
        if tracks:
            _mix(src, tracks, dst, "flac")
            return
        stream = src.streams.audio[0]
        if stream.codec_context.name == "flac":
            out = dst.add_stream_from_template(stream)
            for packet in src.demux(stream):
                if packet.dts is None:
                    continue
                packet.stream = out
                dst.mux(packet)
        else:
            _transcode(src, stream, dst, "flac")


def _write_wav(source: Path, target: Path) -> None:
    with av.open(str(source)) as src, av.open(str(target), "w", format="wav") as dst:
        tracks = _per_source_tracks(src)
        if tracks:
            _mix(src, tracks, dst, "pcm_s16le")
            return
        _transcode(src, src.streams.audio[0], dst, "pcm_s16le")


def _transcode(
    src: av.container.InputContainer, stream: av.audio.stream.AudioStream, dst: av.container.OutputContainer,
    codec: str,
) -> None:
    out = dst.add_stream(codec, rate=stream.rate, layout=stream.layout.name)
    if not isinstance(out, av.audio.stream.AudioStream):
        raise AudioError(f"cannot write {codec} audio")
    resampler = av.AudioResampler(format="s16", layout=stream.layout.name, rate=stream.rate)
    for frame in src.decode(stream):
        for resampled in resampler.resample(frame):
            dst.mux(out.encode(resampled))
    for resampled in resampler.resample(None):
        dst.mux(out.encode(resampled))
    dst.mux(out.encode(None))


class SpeakerPeaks:
    """How loud each side of a call is, over the call: ``buckets`` values from 0 to 1 per speaker, laid over the same
    stretch of time, so a waveform can draw the customer and the agent apart."""

    def __init__(self, seconds: float, customer: list[float], agent: list[float]) -> None:
        self.seconds, self.customer, self.agent = seconds, customer, agent


def _samples(source: Path, index: int) -> tuple[array.array[int], int]:
    """One audio stream of a recording as mono 16-bit samples, and its sample rate."""
    with av.open(str(source)) as container:
        stream = container.streams.audio[index]
        rate = stream.rate
        resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
        out: array.array[int] = array.array("h")
        for frame in container.decode(stream):
            for resampled in resampler.resample(frame):
                out.frombytes(bytes(resampled.planes[0])[: resampled.samples * 2])
    return out, rate


def _peaks(samples: array.array[int], total: int, buckets: int) -> list[float]:
    width = max(1, math.ceil(total / buckets))
    out = []
    for start in range(0, buckets * width, width):
        chunk = samples[start:start + width]
        out.append(round(max(max(chunk), -min(chunk)) / 32768, 4) if len(chunk) else 0.0)
    return out


def speaker_peaks(source: Path, buckets: int) -> SpeakerPeaks | None:
    """The customer's and the agent's loudness over a per-source recording, read from their own tracks. None for a
    recording that holds one mixed track: there is no telling the two apart."""
    if source.suffix.lower() not in CONTAINERS:
        return None
    with av.open(str(source)) as probe:
        tracks = _per_source_tracks(probe)
        if not tracks:
            return None
        positions = {track.metadata.get("title"): n for n, track in enumerate(probe.streams.audio) if track in tracks}
    try:
        customer, rate = _samples(source, positions[CUSTOMER_TRACK])
        agent, _ = _samples(source, positions[AGENT_TRACK])
    except (av.error.FFmpegError, KeyError) as exc:
        raise AudioError(f"could not read the tracks of the recording ({source.name}): {exc}") from exc
    total = max(len(customer), len(agent))
    return SpeakerPeaks(total / rate, _peaks(customer, total, buckets), _peaks(agent, total, buckets))
