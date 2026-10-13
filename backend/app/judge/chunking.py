from __future__ import annotations

from collections.abc import Callable


def chunk_calls(
    call_ids: list[str], size_mb: Callable[[str], float], *, max_calls: int, max_mb: float
) -> list[list[str]]:
    """Split by call count and by audio size, whichever fills first.

    Each recording is read whole, one after another, so the size budget bounds how long a job
    holds the worker.
    """
    chunks: list[list[str]] = []
    current: list[str] = []
    current_mb = 0.0
    for call_id in call_ids:
        size = size_mb(call_id)
        if current and (len(current) >= max_calls or current_mb + size > max_mb):
            chunks.append(current)
            current, current_mb = [], 0.0
        current.append(call_id)
        current_mb += size
    if current:
        chunks.append(current)
    return chunks
