from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, BigId, UTCDateTime


class SimulationScenario(Base):
    """A situation to play against an agent before it is deployed: who calls, what they want, and
    what the agent must (and must not) do about it."""

    __tablename__ = "simulation_scenarios"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    persona: Mapped[str] = mapped_column(Text, nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    user_script: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    expected_tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    forbidden_tool_calls: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    adversarial: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    # A flaky case still runs and shows its result, but is left out of the release check.
    # Canned tool responses, as [{"name": ..., "response": {...}}]; any other tool is blocked in a run.
    mocked_tools: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, server_default="[]")
    # Line conditions and caller behaviors injected into generated calls (see app/simulation/conditions.py).
    conditions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, server_default="{}")
    # Who plays the customer (a key of app/simulation/characters.py), and for a case made from a recording,
    # how it is replayed: "strict" (the original audio) or "script" (the simulator re-says the turns).
    character: Mapped[str] = mapped_column(String(32), nullable=False, server_default="priya")
    replay_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # When the customer spoke in the original call, as [{"text", "start", "end"}], for strict replay.
    customer_turns: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, server_default="[]")
    # Free-form lowercase labels; a case is in a suite when it carries that tag (see app/services/suites.py).
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, server_default="[]")
    quarantined: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    # A generated case waiting for a person to keep or discard it. Drafts never run or count anywhere.
    draft: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    origin: Mapped[str | None] = mapped_column(Text, nullable=True)  # where a generated case came from
    # What the agent is expected to do, in words; the rubric judge scores it as one more criterion.
    expected_behaviour: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Set when the case was promoted from a production call: that call, and what the judge found in it.
    source_call_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    origin_findings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, server_default="[]")
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("organization_id", "key", name="simulation_scenarios_org_key_unique"),
        Index("simulation_scenarios_source_call_unique", "organization_id", "source_call_id", unique=True),
    )


class SimulatedCall(Base):
    """One played trial of a scenario. The scenario's key and title are copied in so the record still
    reads correctly if the scenario is later edited or deleted."""

    __tablename__ = "simulated_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    organization_id: Mapped[int] = mapped_column(BigId, nullable=False)
    run_id: Mapped[int] = mapped_column(
        BigId, ForeignKey("voice_eval_runs.id", ondelete="CASCADE"), nullable=False
    )
    call_id: Mapped[str] = mapped_column(String(255), nullable=False)
    scenario_id: Mapped[int | None] = mapped_column(BigId, nullable=True)
    scenario_key: Mapped[str] = mapped_column(String(64), nullable=False)
    scenario_title: Mapped[str] = mapped_column(String(255), nullable=False)
    trial: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_version: Mapped[str] = mapped_column(String(64), nullable=False)
    recording_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # A call placed through GAF is GAF's: this is its call id there, and the words, tool calls and recording are read
    # from GAF when the call is shown. ``conversation`` then keeps only what the run added (see ``turn_times``).
    gaf_call_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # turns, tool calls made, and what the scenario expected, as the run saw them
    conversation: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # Where the call really is: queued | calling | recording | scoring | scored, or errored | skipped when it ended
    # otherwise. ``error_class`` says why (see services/run_errors.py); ``cost`` is what GAF priced the call at, when it
    # did, and ``elapsed_seconds`` how long it took from first ring to verdict.
    stage: Mapped[str] = mapped_column(String(16), nullable=False, server_default="queued")
    error_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    elapsed_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # A person's decision on the scorer's verdict: {"verdict": "pass"|"fail", "reason", "note", "reviewed_at"}.
    # Kept apart from the eval rows, so the scorer's own verdict is never changed.
    human_review: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (UniqueConstraint("call_id", name="simulated_calls_call_id_unique"),)
