from __future__ import annotations

from dataclasses import replace

from app.asr.base import AsrError, AsrProvider
from app.asr.deepgram import deepgram_asr
from app.asr.mock import mock_asr
from app.conversation import Conversation

_PROVIDERS: dict[str, AsrProvider] = {"mock": mock_asr, "deepgram": deepgram_asr}


def transcribe(conversation: Conversation, provider: str) -> Conversation:
    """The conversation with its turns filled in by the named ASR."""
    asr = _PROVIDERS.get(provider)
    if asr is None:
        raise AsrError(f"unknown ASR provider '{provider}'; use one of {sorted(_PROVIDERS)}")
    if not conversation.audio_path:
        raise AsrError("conversation has no recording to transcribe")
    turns = asr(file_path=conversation.audio_path, call_id=conversation.call_id)
    return replace(conversation, turns=turns)
