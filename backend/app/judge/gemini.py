from __future__ import annotations

from functools import lru_cache

from google import genai
from google.genai import types

from app.config import get_settings
from app.judge.base import VOICE_JUDGE_RESPONSE_SCHEMA, VoiceJudgeError
from app.rubric import Rubric, rubric_response_schema

_MIME_BY_EXT = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "webm": "audio/webm",
}


@lru_cache(maxsize=4)
def _client(api_key: str) -> genai.Client:
    # One client per key: each instance owns an httpx connection pool.
    return genai.Client(api_key=api_key)


def gemini_judge(*, file_path: str, call_id: str, prompt: str, model: str, rubric: Rubric | None = None) -> str:
    api_key = get_settings().gemini_api_key
    if not api_key:
        raise VoiceJudgeError("GEMINI_API_KEY is not set")
    ext = file_path.rsplit(".", 1)[-1].lower()
    with open(file_path, "rb") as handle:
        audio = types.Part.from_bytes(data=handle.read(), mime_type=_MIME_BY_EXT.get(ext, "audio/ogg"))

    response = _client(api_key).models.generate_content(
        model=model,
        contents=[audio],
        config=types.GenerateContentConfig(
            system_instruction=prompt,
            response_mime_type="application/json",
            response_schema=rubric_response_schema() if rubric else VOICE_JUDGE_RESPONSE_SCHEMA,
            temperature=0,
        ),
    )
    return response.text or ""
