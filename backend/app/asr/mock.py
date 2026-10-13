"""Deterministic offline ASR: the call id alone decides the timings, so the demo and the tests need
no keys. It scripts the same exchange as the mock judge, with varied gaps, one long pause and
occasional talk-over, so the timing metrics have something to measure."""

from __future__ import annotations

import hashlib

from app.conversation import Speaker, Turn, Word

_SCRIPT: list[tuple[Speaker, str]] = [
    (Speaker.AGENT, "Hello, thanks for calling. How can I help you today?"),
    (Speaker.CUSTOMER, "Hi, I'd like to order two boxes of the large size, please."),
    (Speaker.AGENT, "Sure. That's three boxes of the small size, is that right?"),
    (Speaker.CUSTOMER, "No, two boxes, the large size."),
    (Speaker.AGENT, "Understood, two large boxes. Can I have your delivery address?"),
    (Speaker.CUSTOMER, "It's 14 Park Street, second floor."),
    (Speaker.AGENT, "Thank you. Your order is placed and will arrive tomorrow. Anything else?"),
    (Speaker.CUSTOMER, "No, that's all. Thanks."),
    (Speaker.AGENT, "Have a great day. Goodbye."),
]

_WORD_SECONDS = 0.35


def mock_asr(*, file_path: str, call_id: str) -> tuple[Turn, ...]:
    digest = hashlib.sha256(call_id.encode()).digest()
    cursor = 0.0
    turns: list[Turn] = []
    for position, (speaker, text) in enumerate(_SCRIPT):
        gap = 0.3 + (digest[position % len(digest)] % 20) / 10  # 0.3 to 2.2 s between speakers
        if position == digest[0] % len(_SCRIPT) and position > 0:
            gap += 6.0  # one long pause per call
        # An agent turn occasionally starts before the customer has finished.
        talk_over = speaker is Speaker.AGENT and position > 0 and digest[(position + 9) % len(digest)] % 7 == 0
        start = max(0.0, cursor - 0.6) if talk_over else cursor + gap
        words: list[Word] = []
        at = start
        for token in text.split():
            words.append(Word(text=token, start=round(at, 2), end=round(at + _WORD_SECONDS, 2)))
            at += _WORD_SECONDS
        turns.append(
            Turn(index=position + 1, speaker=speaker, text=text, start=round(start, 2), end=round(at, 2),
                 words=tuple(words))
        )
        cursor = at
    return tuple(turns)
