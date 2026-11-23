"""Deepgram speech-to-text for recorded calls: who spoke when, with word timestamps, so the timing
metrics are measured from the audio instead of invented.

A stereo WAV is transcribed per channel (each channel is one speaker, so overlap is real). Anything else
is diarized from one channel, which separates voices by sound and can be wrong on short or noisy calls.
Either way the speaker who talks first is taken to be the agent, unless configured otherwise."""

from __future__ import annotations

import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app.asr.base import AsrError
from app.config import get_settings
from app.conversation import Speaker, Turn, Word

API_URL = "https://api.deepgram.com/v1/listen"
# Utterances of one speaker closer than this are one turn; a longer gap is silence worth measuring.
MERGE_GAP_SECONDS = 0.7

_CONTENT_TYPES = {
    "wav": "audio/wav", "mp3": "audio/mpeg", "ogg": "audio/ogg", "flac": "audio/flac",
    "m4a": "audio/mp4", "webm": "audio/webm",
}


@dataclass
class _Pending:
    """A turn being built: consecutive utterances of one speaker are merged into it."""

    speaker: Speaker
    text: str
    start: float
    end: float
    words: list[Word] = field(default_factory=list)


def _is_stereo_wav(path: Path) -> bool:
    if path.suffix.lower() != ".wav":
        return False
    try:
        with wave.open(str(path), "rb") as handle:
            return handle.getnchannels() == 2
    except (wave.Error, EOFError):
        return False


def build_params(path: Path, model: str, language: str = "multi") -> dict[str, str]:
    params = {"model": model, "language": language, "utterances": "true", "punctuate": "true", "smart_format": "true"}
    if _is_stereo_wav(path):
        params["multichannel"] = "true"
    else:
        params["diarize"] = "true"
    return params


def parse_response(body: dict[str, Any], *, by_channel: bool, first_is_agent: bool) -> tuple[Turn, ...]:
    """Turns from Deepgram's utterances. Raises AsrError when the reply is not a transcript."""
    results = body.get("results")
    if not isinstance(results, dict):
        raise AsrError("Deepgram returned no results")
    utterances = results.get("utterances") or []

    key = "channel" if by_channel else "speaker"
    ordered = sorted(
        (u for u in utterances if isinstance(u, dict) and str(u.get("transcript", "")).strip()),
        key=lambda u: float(u.get("start", 0)),
    )
    if not ordered:
        return ()

    first = ordered[0].get(key)
    first_role, other_role = (Speaker.AGENT, Speaker.CUSTOMER) if first_is_agent else (Speaker.CUSTOMER, Speaker.AGENT)

    merged: list[_Pending] = []
    for u in ordered:
        # More than two voices can come from diarization noise; all but the first voice count as the other side.
        speaker = first_role if u.get(key) == first else other_role
        words = [
            Word(text=str(w.get("punctuated_word") or w.get("word", "")), start=float(w["start"]), end=float(w["end"]))
            for w in u.get("words", [])
            if isinstance(w, dict) and "start" in w and "end" in w
        ]
        item = _Pending(speaker, str(u["transcript"]).strip(), float(u["start"]), float(u["end"]), words)
        last = merged[-1] if merged else None
        if last and last.speaker is speaker and item.start - last.end <= MERGE_GAP_SECONDS:
            last.text += " " + item.text
            last.end = max(last.end, item.end)
            last.words += words
        else:
            merged.append(item)

    return tuple(
        Turn(index=i + 1, speaker=m.speaker, text=m.text, start=round(m.start, 2), end=round(m.end, 2),
             words=tuple(m.words))
        for i, m in enumerate(merged)
    )


def deepgram_asr(*, file_path: str, call_id: str) -> tuple[Turn, ...]:
    settings = get_settings()
    if not settings.deepgram_api_key:
        raise AsrError("DEEPGRAM_API_KEY is not set")
    path = Path(file_path)
    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > settings.max_recording_mb:
        raise AsrError(f"recording is {size_mb:.1f} MB, above the {settings.max_recording_mb:g} MB limit")

    params = build_params(path, settings.deepgram_model, settings.deepgram_language)
    headers = {
        "Authorization": f"Token {settings.deepgram_api_key}",
        "Content-Type": _CONTENT_TYPES.get(path.suffix.lower().lstrip("."), "application/octet-stream"),
    }
    try:
        response = httpx.post(
            API_URL, params=params, headers=headers, content=path.read_bytes(),
            timeout=settings.deepgram_timeout_seconds,
        )
    except httpx.HTTPError as exc:
        raise AsrError(f"Deepgram request failed: {exc}") from exc
    if response.status_code in (401, 403):
        raise AsrError("Deepgram rejected the API key")
    if response.status_code >= 400:
        raise AsrError(f"Deepgram returned {response.status_code}: {response.text[:200]}")
    try:
        body = response.json()
    except ValueError as exc:
        raise AsrError("Deepgram returned a reply that is not JSON") from exc
    return parse_response(
        body, by_channel="multichannel" in params, first_is_agent=settings.asr_first_speaker_is_agent
    )
