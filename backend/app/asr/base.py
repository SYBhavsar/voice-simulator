"""Speech-to-text, kept apart from the judge so the transcript and timings the metrics read are not
produced by the model that grades them."""

from __future__ import annotations

from typing import Protocol

from app.conversation import Turn


class AsrError(Exception):
    """The recording could not be transcribed."""


class AsrProvider(Protocol):
    def __call__(self, *, file_path: str, call_id: str) -> tuple[Turn, ...]:
        """Diarized turns with word timestamps, ordered by start time and numbered from 1."""
        ...
