"""The voice characters a case can use as its customer: a fixed library. Priya is the baseline pace; the
others change how long the customer waits before speaking and how fast they talk. The mock simulator has no
voices, so a character shows up only as pacing; a real simulator would add its voice and speaking style."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Character:
    id: str
    name: str
    description: str
    gap: float  # seconds the customer waits after the agent finishes
    pace: float  # 1.0 is the baseline speaking rate; larger is slower


CHARACTERS: tuple[Character, ...] = (
    Character("orig", "Original voice", "The recorded caller", 0.4, 1.0),
    Character("priya", "Priya", "Brisk, impatient", 0.4, 1.0),
    Character("marcus", "Marcus", "Calm, soft-spoken", 0.8, 1.15),
    Character("anjali", "Anjali", "Hinglish, code-switching", 0.5, 1.0),
    Character("dev", "Dev", "Long pauses, mumbles", 1.8, 1.3),
    Character("rosa", "Rosa", "Interrupts often", 0.25, 0.9),
)
DEFAULT_CHARACTER = "priya"


def character_by_id(character_id: str) -> Character:
    return next((c for c in CHARACTERS if c.id == character_id), CHARACTERS[1])
