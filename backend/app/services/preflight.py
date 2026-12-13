"""Checks run before a simulation, so a missing key or a dead GAF is named up front instead of showing up as every
call erroring. Each check says what it found and, when it fails, what to do."""

from __future__ import annotations

import base64
import json
import socket
import time
from datetime import UTC, datetime
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.schemas.simulation import MAX_TRIALS, Check, Limits, Preflight
from app.services.rules import get_voice_judge_rule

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


def _check(key: str, name: str, ok: bool, reason: str) -> Check:
    return Check(key=key, name=name, ok=ok, reason=reason)


def _gaf_token(settings: Settings, skip: str | None) -> Check:
    name = "GAF token"
    if skip:
        return _check("gaf_token", name, True, f"Not needed: {skip}.")
    if not settings.gaf_token:
        return _check("gaf_token", name, False, "GAF_TOKEN is not set. Calls are placed as a GAF user.")
    expiry = _token_expiry(settings.gaf_token)
    if expiry is not None and expiry <= time.time():
        when = datetime.fromtimestamp(expiry, UTC).strftime("%Y-%m-%d %H:%M UTC")
        return _check("gaf_token", name, False, f"The GAF token expired on {when}. Sign in to GAF, update GAF_TOKEN.")
    return _check("gaf_token", name, True, "GAF_TOKEN is set.")


def _gaf_socket(settings: Settings, skip: str | None) -> Check:
    name = "GAF voice socket"
    if skip:
        return _check("gaf_socket", name, True, f"Not needed: {skip}.")
    url = urlparse(settings.gaf_ws_url)
    host, port = url.hostname or "", url.port or (443 if url.scheme == "wss" else 80)
    try:
        socket.create_connection((host, port), timeout=SOCKET_TIMEOUT_SECONDS).close()
    except OSError as exc:
        return _check("gaf_socket", name, False, f"Cannot reach GAF at {host}:{port} ({exc}). Is GAF running?")
    return _check("gaf_socket", name, True, f"GAF is listening at {host}:{port}.")


def _gemini(settings: Settings, caller: bool, judge: bool) -> Check:
    name = "Gemini key"
    if not (caller or judge):
        return _check("gemini_key", name, True, "Not needed: neither the caller nor the judge uses Gemini.")
    if settings.gemini_api_key:
        return _check("gemini_key", name, True, "GEMINI_API_KEY is set.")
    used = " and ".join(n for n, on in (("the caller's voice", caller), ("the judge", judge)) if on)
    return _check("gemini_key", name, False, f"GEMINI_API_KEY is not set. It is used for {used}.")


def run_preflight(session: Session, org_id: int, recorded: bool) -> Preflight:
    settings = get_settings()
    rule = get_voice_judge_rule(session, org_id)
    live = settings.simulator_provider == "gaf" and not recorded
    skip = None if live else ("this run plays recorded calls" if recorded else "the simulator is not GAF")
    if rule is None:
        judge = _check("judge_rule", "Judge rule", False, "No active voice judge. Add one in Eval Settings first.")
    else:
        judge = _check("judge_rule", "Judge rule", True, f"Active judge: {rule.agent.provider} / {rule.agent.model}.")
    checks = [
        _gaf_token(settings, skip), _gaf_socket(settings, skip),
        _gemini(settings, live, rule is not None and rule.agent.provider == "google"), judge,
    ]
    return Preflight(
        ok=all(c.ok for c in checks), checks=checks,
        limits=Limits(max_concurrent=settings.sim_max_concurrent, max_trials=MAX_TRIALS),
    )
