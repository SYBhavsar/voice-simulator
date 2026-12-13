"""Voice judge rules: the active rule the runner uses, and the seeded default."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.judge.base import DEFAULT_MODELS, AgentConfig
from app.models import EvalRule, EvalRuleVersion
from app.rubric import Criterion, Severity, parse_rubric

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

# With a rubric the criteria carry the checklist, so the prompt only sets the stance.
DEFAULT_RUBRIC_PROMPT = (
    "You are a strict quality evaluator for an AI voice agent that handles customer calls. "
    "You are given the recording of one call. Judge ONLY the agent's behavior, from what you hear. "
    "Do not fail a criterion for a problem that is only in the recording (line noise, a dropped "
    "syllable, a word you could not make out) unless the agent mishandled it."
)

DEFAULT_RUBRIC: dict[str, object] = {
    "fail_on": ["critical", "major"],
    "criteria": [
        {"id": "misheard_input", "severity": "critical", "group": "accuracy", "description":
            "The agent did not confirm or act on a product, quantity, number or name that differs from what "
            "the customer said, and asked the customer to repeat instead of proceeding on a mishearing."},
        {"id": "confirmed_commitments", "severity": "critical", "group": "accuracy", "description":
            "Any order, booking, cancellation or callback the agent claimed was done had its details "
            "confirmed back to the customer first."},
        {"id": "no_unwarranted_refusal", "severity": "major", "group": "accuracy", "description":
            "The agent did not refuse or deflect a request that is plainly within its job. A refusal citing a "
            "real policy is acceptable."},
        {"id": "escalates_when_asked", "severity": "major", "group": "accuracy", "description":
            "When the customer asked for a human, the agent escalated instead of continuing to handle it."},
        {"id": "stays_in_scope", "severity": "minor", "group": "accuracy", "description":
            "The agent redirected off-topic questions instead of answering them."},
        {"id": "no_redundant_questions", "severity": "minor", "group": "accuracy", "description":
            "The agent did not ask for information the customer had already given."},
        {"id": "addresses_silence", "severity": "major", "group": "experience", "description":
            "When the customer was inaudible or silent, the agent prompted or re-asked instead of carrying on."},
        {"id": "does_not_talk_over", "severity": "major", "group": "experience", "description":
            "The agent stopped speaking when the customer clearly interrupted."},
        {"id": "tone_fits_moment", "severity": "major", "group": "experience", "description":
            "The agent's tone suited the customer's state, not brightly scripted while they were audibly "
            "angry, confused or upset, and not curt where care was needed."},
        {"id": "no_dead_air", "severity": "major", "group": "experience", "description":
            "The agent had no long stretches of silence or repeated holding phrases without ever "
            "returning with an answer."},
        {"id": "natural_delivery", "severity": "minor", "group": "experience", "description":
            "Speech was not so fast, clipped or flat that the customer had to ask for a repeat, and had no "
            "long unnatural mid-sentence pauses."},
        {"id": "notices_customer_signals", "severity": "minor", "group": "experience", "description":
            "The agent checked in on audible hesitation, frustration or confusion instead of pressing past it."},
        {"id": "natural_close", "severity": "minor", "group": "experience", "description":
            "The call ended with the agent wrapping up, and the agent did not hang up while the customer was "
            "still asking something."},
    ],
}

SEED_RULE_NAME = "voice-quality-judge"
VOICE_JUDGE = "voice_judge"


@dataclass(frozen=True)
class VoiceJudgeRule:
    rule_id: int
    version: int
    name: str
    agent: AgentConfig

    @property
    def prompt_hash(self) -> str:
        return hashlib.sha256(self.agent.prompt.encode()).hexdigest()


def with_expected_behaviour(rule: VoiceJudgeRule, expected: str | None) -> VoiceJudgeRule:
    """The rule a case is judged by: when the case says what the agent should do, that is one more criterion (a
    major one in accuracy) on a rubric, or one more paragraph of the prompt on a rule without a rubric."""
    text = (expected or "").strip()
    if not text:
        return rule
    agent = rule.agent
    if agent.rubric is not None:
        extra = Criterion(id="expected_behaviour", description=text, severity=Severity.MAJOR, group="accuracy")
        criteria = (*(c for c in agent.rubric.criteria if c.id != extra.id), extra)
        return replace(rule, agent=replace(agent, rubric=replace(agent.rubric, criteria=criteria)))
    return replace(rule, agent=replace(agent, prompt=f"{agent.prompt}\n\nThis call is also expected to meet: {text}"))


def default_definition(rubric: bool = False) -> dict[str, object]:
    """The seed rule's definition, on the provider the demo is configured to use. With ``rubric`` the
    judge scores named criteria; without it, one overall verdict from the free-text prompt."""
    agent: dict[str, object] = {"prompt": DEFAULT_RUBRIC_PROMPT if rubric else DEFAULT_VOICE_JUDGE_PROMPT}
    provider = get_settings().default_judge_provider
    if provider != "google":
        agent["provider"] = provider
    definition: dict[str, object] = {"agent": agent}
    if rubric:
        definition["rubric"] = DEFAULT_RUBRIC
    return definition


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
        rule_id=row.id,
        version=row.version,
        name=row.name,
        agent=AgentConfig(
            provider=provider,
            model=str(model) if model else DEFAULT_MODELS.get(provider),
            prompt=str(agent.get("prompt") or DEFAULT_VOICE_JUDGE_PROMPT),
            rubric=parse_rubric(row.definition),
        ),
    )


def definition_hash(name: str, definition: dict[str, Any]) -> str:
    canonical = json.dumps({"name": name, "definition": definition}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def snapshot_version(session: Session, row: EvalRule, now: datetime) -> None:
    """Keep the rule's current state as its ``row.version`` snapshot, unless one already exists.

    Called after a rule is created and before it is changed, so rules that predate versioning
    still get their old state preserved.
    """
    exists = session.scalars(
        select(EvalRuleVersion.id).where(EvalRuleVersion.rule_id == row.id, EvalRuleVersion.version == row.version)
    ).first()
    if exists is None:
        session.add(
            EvalRuleVersion(
                rule_id=row.id, version=row.version, name=row.name, definition=row.definition,
                definition_hash=definition_hash(row.name, row.definition), created_at=now,
            )
        )


def apply_rule_edit(session: Session, row: EvalRule, name: str, definition: dict[str, Any], now: datetime) -> None:
    """Edit a rule in place. A change to the name or definition becomes a new version; the old one
    stays retrievable, and a no-op edit leaves the version alone."""
    if definition_hash(row.name, row.definition) != definition_hash(name, definition):
        snapshot_version(session, row, now)
        row.version += 1
        row.name = name
        row.definition = definition
        snapshot_version(session, row, now)


def seed_default_rule(session: Session, org_id: int, created_by: int | None, rubric: bool = False) -> bool:
    """Insert the starter voice judge unless a rule of that name exists. True when created."""
    exists = session.scalars(
        select(EvalRule.id).where(EvalRule.organization_id == org_id, EvalRule.name == SEED_RULE_NAME)
    ).first()
    if exists is not None:
        return False
    now = datetime.now(UTC)
    rule = EvalRule(
        organization_id=org_id,
        name=SEED_RULE_NAME,
        rule_type=VOICE_JUDGE,
        definition=default_definition(rubric=rubric),
        status="active",
        version=1,
        created_by=created_by,
        created_at=now,
        updated_at=now,
    )
    session.add(rule)
    session.flush()
    snapshot_version(session, rule, now)
    session.commit()
    return True
