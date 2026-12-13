"""Checks run before a call is placed, so a missing key or a dead GAF is named up front instead of showing up as the
call erroring. Each check says what it found and, when it fails, what to do."""

from __future__ import annotations

import base64
import json
import socket
import time
from datetime import UTC, datetime
from urllib.parse import urlparse

from app.config import Settings, get_settings
from app.schemas.runs import Check, Preflight

SOCKET_TIMEOUT_SECONDS = 3.0


def _token_expiry(token: str) -> float | None:
    """When a JWT says it expires; None for a token that is not one (it is then only checked for being set)."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        return float(payload["exp"])
    except (ValueError, KeyError, TypeError):
        return None


def _gaf_token(settings: Settings) -> Check:
    name = "GAF token"
    if not settings.gaf_token:
        return Check(key="gaf_token", name=name, ok=False, reason="GAF_TOKEN is not set. Calls are placed as a GAF user.")
    expiry = _token_expiry(settings.gaf_token)
    if expiry is not None and expiry <= time.time():
        when = datetime.fromtimestamp(expiry, UTC).strftime("%Y-%m-%d %H:%M UTC")
        return Check(
            key="gaf_token", name=name, ok=False,
            reason=f"The GAF token expired on {when}. Sign in to GAF, update GAF_TOKEN.",
        )
    return Check(key="gaf_token", name=name, ok=True, reason="GAF_TOKEN is set.")


def _gaf_socket(settings: Settings) -> Check:
    name = "GAF voice socket"
    url = urlparse(settings.gaf_ws_url)
    host, port = url.hostname or "", url.port or (443 if url.scheme == "wss" else 80)
    try:
        socket.create_connection((host, port), timeout=SOCKET_TIMEOUT_SECONDS).close()
    except OSError as exc:
        return Check(
            key="gaf_socket", name=name, ok=False, reason=f"Cannot reach GAF at {host}:{port} ({exc}). Is GAF running?"
        )
    return Check(key="gaf_socket", name=name, ok=True, reason=f"GAF is listening at {host}:{port}.")


def _gemini(settings: Settings) -> Check:
    name = "Gemini key"
    if settings.gemini_api_key:
        return Check(key="gemini_key", name=name, ok=True, reason="GEMINI_API_KEY is set.")
    return Check(key="gemini_key", name=name, ok=False, reason="GEMINI_API_KEY is not set. It gives the caller its voice.")


def run_preflight() -> Preflight:
    settings = get_settings()
    checks = [_gaf_token(settings), _gaf_socket(settings), _gemini(settings)]
    return Preflight(ok=all(c.ok for c in checks), checks=checks)
