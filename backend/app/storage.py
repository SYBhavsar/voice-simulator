from __future__ import annotations

from pathlib import Path

from app.audio import flac_for
from app.config import get_settings


def resolve(stored_path: str) -> Path | None:
    """Resolve a recording path as stored in the DB to a file on disk, or None if it is missing."""
    path = Path(stored_path)
    candidates = [path] if path.is_absolute() else [get_settings().storage_dir / path]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def real_clip(clip: str) -> Path | None:
    """A customer clip of a real call (a path relative to the real calls folder), or None when it is not there."""
    root = get_settings().real_calls_dir.resolve()
    path = (root / clip).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


def resolve_audio(stored_path: str) -> Path | None:
    """Like ``resolve``, but a file the judges and the browser cannot read (Matroska) comes back as a FLAC copy.
    Raises ``AudioError`` when the audio cannot be read."""
    path = resolve(stored_path)
    return flac_for(path) if path is not None else None
