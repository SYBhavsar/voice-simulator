from __future__ import annotations

from pathlib import Path

from app.config import get_settings


def resolve(stored_path: str) -> Path | None:
    """Resolve a recording path as stored in the DB to a file on disk, or None if it is missing."""
    path = Path(stored_path)
    candidates = [path] if path.is_absolute() else [get_settings().storage_dir / path]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None
