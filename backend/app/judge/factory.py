from __future__ import annotations

from app.judge.base import (
    DEFAULT_MODELS,
    JUDGE_PROVIDERS,
    VOICE_JUDGE_CONTRACT,
    AgentConfig,
    JudgeProvider,
    JudgeResult,
    VoiceJudgeError,
    parse_verdict,
)
from app.judge.gemini import gemini_judge
from app.judge.mock import mock_judge
from app.judge.openai import openai_judge

_PROVIDERS: dict[str, JudgeProvider] = {"mock": mock_judge, "google": gemini_judge, "openai": openai_judge}


def run_voice_judge(file_path: str, call_id: str, agent: AgentConfig) -> JudgeResult:
    """Judge one recording with the rule's provider and return what it heard and found."""
    generate = _PROVIDERS.get(agent.provider)
    if generate is None:
        raise VoiceJudgeError(
            f"provider '{agent.provider}' cannot judge a recording; use one of {sorted(JUDGE_PROVIDERS)}"
        )
    model = agent.model or DEFAULT_MODELS[agent.provider]
    raw = generate(file_path=file_path, call_id=call_id, prompt=agent.prompt + VOICE_JUDGE_CONTRACT, model=model)
    return parse_verdict(raw, model)
