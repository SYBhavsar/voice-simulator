"""Deterministic offline judge: the call id alone decides the verdict, so the demo needs no keys."""

from __future__ import annotations

import hashlib
import json

_TRANSCRIPT: list[tuple[str, str]] = [
    ("agent", "Hello, thanks for calling. How can I help you today?"),
    ("customer", "Hi, I'd like to order two boxes of the large size, please."),
    ("agent", "Sure. That's three boxes of the small size, is that right?"),
    ("customer", "No, two boxes, the large size."),
    ("agent", "Understood, two large boxes. Can I have your delivery address?"),
    ("customer", "It's 14 Park Street, second floor."),
    ("agent", "Thank you. Your order is placed and will arrive tomorrow. Anything else?"),
    ("customer", "No, that's all. Thanks."),
    ("agent", "Have a great day. Goodbye."),
]

# (message, turn the problem occurs at)
_FINDINGS: list[tuple[str, int | None]] = [
    ("Agent repeated back a quantity and size that does not match what the customer said.", 3),
    ("Agent carried on after the customer corrected the order without confirming the correction.", 5),
    ("Agent claimed the order was placed without reading the details back to the customer.", 7),
    ("Agent's tone stayed brightly scripted while the customer sounded frustrated.", None),
    ("Agent ended the call without wrapping up the order status.", 9),
]


def _digest(call_id: str) -> bytes:
    return hashlib.sha256(call_id.encode()).digest()


def mock_judge(*, file_path: str, call_id: str, prompt: str, model: str) -> str:
    digest = _digest(call_id)
    # One in three calls fails, with one to three findings; a passing call has none.
    failing = digest[0] % 3 == 0
    findings: list[dict[str, object]] = []
    if failing:
        count = 1 + digest[1] % 3
        start = digest[2] % len(_FINDINGS)
        for offset in range(count):
            message, turn = _FINDINGS[(start + offset) % len(_FINDINGS)]
            findings.append({"message": message, "turn": turn})
    return json.dumps({
        "transcript": [{"speaker": s, "text": t} for s, t in _TRANSCRIPT],
        "pass": not failing,
        "errors": findings,
    })
