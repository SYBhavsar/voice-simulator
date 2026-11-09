"""Make recordings readable by what reads audio.

Real call dumps are Matroska (.mkv) files holding FLAC. The judges and the speech-to-text take FLAC but not that
container (OpenAI takes only wav or mp3), and a browser cannot play it. So readers get an unwrapped copy, cached
under ``storage/converted/``; the original is never touched. The FLAC inside is copied across as it is (no
re-encoding), and any other audio codec is decoded and encoded again. Everything else is used as it is."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from pathlib import Path

import av

from app.config import get_settings

CONTAINERS = {".mkv", ".mka"}  # Matroska: not accepted by the judges or the speech-to-text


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
    key = hashlib.sha256(f"{source.resolve()}:{stat.st_mtime_ns}:{stat.st_size}:{kind}".encode()).hexdigest()[:32]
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


def _write_flac(source: Path, target: Path) -> None:
    with av.open(str(source)) as src, av.open(str(target), "w", format="flac") as dst:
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
