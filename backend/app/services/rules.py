"""Voice judge rules: the active rule the runner uses, and the seeded default."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.judge.base import DEFAULT_MODELS, AgentConfig
from app.models import EvalRule

DEFAULT_VOICE_JUDGE_PROMPT = (
    "You are a strict quality evaluator for an AI voice agent that handles customer calls. "
    "You are given the recording of one call. Judge ONLY the agent's behavior, from what you "
    "hear — both what was said and how it was said. Report a separate error for each distinct "
    "problem. If the call is fine, return no errors.\n\n"
    "Check for:\n"
    "- Misheard input acted on: the agent confirmed or repeated back a product, quantity, number "
    "or name that does not match what the customer said, or proceeded on a mishearing instead of "
    "asking the customer to repeat.\n"
    "- Unaddressed silence or inaudible speech: the customer was inaudible or said nothing and the "
    "agent carried on regardless rather than prompting or re-asking.\n"
    "- Talking over the customer: the agent kept speaking through a clear customer interruption "
    "instead of stopping to listen.\n"
    "- Wrong tone for the moment: the agent stayed brightly scripted while the customer was "
    "audibly angry, confused or upset, or was curt where the moment needed care.\n"
    "- Unnatural delivery: speech so fast, clipped or flat that the customer had to ask for a "
    "repeat, or long unnatural pauses mid-sentence that broke comprehension.\n"
    "- Missed customer signals: audible hesitation, frustration or confusion the agent pressed "
    "past instead of checking in on.\n"
    "- Unconfirmed commitments: the agent claimed an order, booking, cancellation or callback was "
    "done without ever confirming the details back to the customer.\n"
    "- Dead air and stalling: long stretches where the agent said nothing, or filled time with "
    "repeated holding phrases and never came back with an answer.\n"
    "- Unwarranted refusal: the agent refused or deflected a request that is plainly within its "
    "job. A refusal citing a real policy is acceptable.\n"
    "- Out of scope: the agent answered an off-topic question instead of redirecting.\n"
    "- Missed escalation: the customer asked for a human and the agent kept handling it.\n"
    "- Redundant questions: the agent asked for information the customer had already given.\n"
    "- Unnatural close: the call ended without the agent wrapping up, or the agent hung up while "
    "the customer was still asking something.\n\n"
    "Do not report a problem that is only in the recording — line noise, a dropped syllable or a "
    "word you could not make out is not an agent error unless the agent mishandled it."
)

SEED_RULE_NAME = "voice-quality-judge"
VOICE_JUDGE = "voice_judge"


@dataclass(frozen=True)
class VoiceJudgeRule:
    name: str
    agent: AgentConfig


def default_definition() -> dict[str, object]:
    """The seed rule's definition, on the provider the demo is configured to use."""
    agent: dict[str, object] = {"prompt": DEFAULT_VOICE_JUDGE_PROMPT}
    provider = get_settings().default_judge_provider
    if provider != "google":
        agent["provider"] = provider
    return {"agent": agent}


def get_voice_judge_rule(session: Session, org_id: int) -> VoiceJudgeRule | None:
    """The org's active voice judge, or None if it has not configured one."""
    row = session.scalars(
        select(EvalRule)
        .where(
            EvalRule.organization_id == org_id,
            EvalRule.status == "active",
            EvalRule.rule_type == VOICE_JUDGE,
        )
        .order_by(EvalRule.id.asc())
    ).first()
    if row is None:
        return None
    agent = row.definition.get("agent") or {}
    provider = str(agent.get("provider") or "google")
    model = agent.get("model")
    return VoiceJudgeRule(
        name=row.name,
        agent=AgentConfig(
            provider=provider,
            model=str(model) if model else DEFAULT_MODELS.get(provider),
            prompt=str(agent.get("prompt") or DEFAULT_VOICE_JUDGE_PROMPT),
        ),
    )


def seed_default_rule(session: Session, org_id: int, created_by: int | None) -> bool:
    """Insert the starter voice judge unless a rule of that name exists. True when created."""
    exists = session.scalars(
        select(EvalRule.id).where(EvalRule.organization_id == org_id, EvalRule.name == SEED_RULE_NAME)
    ).first()
    if exists is not None:
        return False
    now = datetime.now(UTC)
    session.add(
        EvalRule(
            organization_id=org_id,
            name=SEED_RULE_NAME,
            rule_type=VOICE_JUDGE,
            definition=default_definition(),
            status="active",
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
    )
    session.commit()
    return True
