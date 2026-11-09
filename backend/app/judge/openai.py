from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam

from app.audio import AudioError, wav_for
from app.config import get_settings
from app.judge.base import VoiceJudgeError
from app.rubric import RUBRIC_OPENAI_JSON_SHAPE, Rubric

# OpenAI's audio models take only these, and refuse enforced JSON output, so the reply's shape
# is asked for in the prompt and checked on return.
_AUDIO_FORMATS = {"wav", "mp3"}
OPENAI_JSON_SHAPE = (
    "\n\nReply with only a JSON object, and no other text, of exactly this shape: "
    '{"transcript": [{"speaker": "customer" or "agent", "text": "..."}], "pass": true or false, '
    '"errors": [{"message": "...", "turn": the 1-based turn number, or null}]}'
)


@lru_cache(maxsize=4)
def _client(api_key: str) -> OpenAI:
    return OpenAI(api_key=api_key)


def openai_judge(*, file_path: str, call_id: str, prompt: str, model: str, rubric: Rubric | None = None) -> str:
    api_key = get_settings().openai_api_key
    if not api_key:
        raise VoiceJudgeError("OPENAI_API_KEY is not set")
    ext = file_path.rsplit(".", 1)[-1].lower()
    if ext not in _AUDIO_FORMATS:
        try:  # anything else (FLAC, an unwrapped mkv) is decoded to a WAV copy
            file_path = str(wav_for(Path(file_path)))
        except AudioError as exc:
            raise VoiceJudgeError(str(exc)) from exc
        ext = "wav"
    with open(file_path, "rb") as handle:
        audio = base64.b64encode(handle.read()).decode()

    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": prompt + (RUBRIC_OPENAI_JSON_SHAPE if rubric else OPENAI_JSON_SHAPE)},
        {
            "role": "user",
            "content": [
                {"type": "input_audio", "input_audio": {"data": audio, "format": "wav" if ext == "wav" else "mp3"}}
            ],
        },
    ]
    response = _client(api_key).chat.completions.create(
        model=model, modalities=["text"], temperature=0, messages=messages
    )
    return (response.choices[0].message.content if response.choices else "") or ""
