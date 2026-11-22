"""Caller speed: the caller's audio, time-stretched on its way to the agent with the pitch kept.

``fast`` plays the caller 1.3x faster, ``slow`` 0.75x. Both are ffmpeg's ``atempo`` filter run through PyAV on a
stream of PCM16 mono 24 kHz, so the agent hears exactly this speed whatever the caller model does. A factor of 1.0
passes the bytes through untouched."""

from __future__ import annotations

from fractions import Fraction

import av

RATE = 24000
FAST = 1.3
SLOW = 0.75


def speed_factor(behaviors: tuple[str, ...] | list[str]) -> float:
    if "fast" in behaviors:
        return FAST
    if "slow" in behaviors:
        return SLOW
    return 1.0


class SpeedStretcher:
    """``push`` PCM in, get the stretched PCM that is ready; ``flush`` drains what the filter still holds."""

    def __init__(self, factor: float) -> None:
        self._factor = factor
        self._pts = 0
        self._graph: av.filter.Graph | None = None
        if factor != 1.0:
            graph = av.filter.Graph()
            source = graph.add_abuffer(format="s16", sample_rate=RATE, layout="mono", time_base=Fraction(1, RATE))
            tempo = graph.add("atempo", f"{factor:.4f}")
            sink = graph.add("abuffersink")
            source.link_to(tempo)
            tempo.link_to(sink)
            graph.configure()
            self._graph = graph

    def _drain(self) -> bytes:
        assert self._graph is not None
        out = bytearray()
        while True:
            try:
                frame = self._graph.pull()
            except (av.error.BlockingIOError, av.error.EOFError):
                break
            if isinstance(frame, av.AudioFrame):
                out += bytes(frame.planes[0])[: frame.samples * 2]
        return bytes(out)

    def push(self, pcm: bytes) -> bytes:
        if self._graph is None or not pcm:
            return pcm
        samples = len(pcm) // 2
        frame = av.AudioFrame(format="s16", layout="mono", samples=samples)
        frame.sample_rate = RATE
        frame.pts = self._pts
        frame.time_base = Fraction(1, RATE)
        frame.planes[0].update(pcm[: samples * 2])
        self._pts += samples
        self._graph.push(frame)
        return self._drain()

    def flush(self) -> bytes:
        if self._graph is None:
            return b""
        self._graph.push(None)
        return self._drain()
