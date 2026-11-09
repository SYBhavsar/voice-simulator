from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.voice_eval import CriterionOut, Finding, MetricOut, MetricSummary, RunSummary

_NAME = r"^[a-z][a-z0-9_]{1,62}$"
CharacterId = Literal["orig", "priya", "marcus", "anjali", "dev", "rosa"]
ReplayMode = Literal["strict", "script"]


class ToolCallSpec(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(..., pattern=_NAME)
    arguments: dict[str, Any] = {}


class Conditions(BaseModel):
    """Realistic conditions for a generated call: 0 is clean, 3 is the harshest."""

    model_config = {"extra": "forbid"}

    noise: int = Field(default=0, ge=0, le=3)
    second_speaker: int = Field(default=0, ge=0, le=3)
    codec: int = Field(default=0, ge=0, le=3)  # audio quality: phone quality, then 3% and 8% dropped frames
    latency: int = Field(default=0, ge=0, le=3)  # +0, 200, 400, 800 ms
    jitter: int = Field(default=0, ge=0, le=3)  # 0, 30, 80, 200 ms
    behaviors: list[Literal["interrupts", "silence", "fast", "changes"]] = []


class ConditionCheck(BaseModel):
    condition: str
    level: int
    target: float
    measured: float
    unit: str
    ok: bool  # the rendered call matches what the level promises


class MockedTool(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(..., pattern=_NAME)
    response: dict[str, Any] = {}


class ScenarioBase(BaseModel):
    model_config = {"extra": "forbid"}

    key: str = Field(..., pattern=_NAME)
    title: str = Field(..., min_length=1, max_length=255)
    persona: str = Field(..., min_length=1)
    goal: str = Field(..., min_length=1)
    user_script: list[str] = Field(..., min_length=1)
    expected_tool_calls: list[ToolCallSpec] = []
    forbidden_tool_calls: list[str] = []
    mocked_tools: list[MockedTool] = []
    conditions: Conditions = Conditions()
    character: CharacterId = "priya"
    adversarial: bool = False


class ScenarioPayload(ScenarioBase):
    """What a person submits: it must say what the agent has to (or must not) do, so it can be scored.
    Cases promoted from production calls skip this and are scored by the rubric judge alone."""

    replay_mode: ReplayMode | None = None

    @model_validator(mode="after")
    def _replay_needs_a_recording(self) -> ScenarioPayload:
        if self.replay_mode is not None:
            raise ValueError("a replay mode needs a recording; it is set on cases promoted from production calls")
        return self

    @model_validator(mode="after")
    def _has_an_outcome(self) -> ScenarioPayload:
        if not self.expected_tool_calls and not self.forbidden_tool_calls:
            raise ValueError("a scenario needs at least one expected or forbidden tool call to be scored")
        return self


class ScenarioPatch(BaseModel):
    """The only parts of a scenario that can be edited after it is created. Only the fields sent change."""

    model_config = {"extra": "forbid"}

    conditions: Conditions | None = None
    mocked_tools: list[MockedTool] | None = None
    character: CharacterId | None = None
    replay_mode: ReplayMode | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> ScenarioPatch:
        if not self.model_fields_set:
            raise ValueError("send at least one of conditions, mocked_tools, character, replay_mode")
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("none of the editable fields can be null")
        return self


class CustomerTurn(BaseModel):
    text: str
    start: float
    end: float


class ScenarioOut(ScenarioBase):
    id: int
    customer_turns: list[CustomerTurn] = []  # when the customer spoke in the original call
    replay_mode: ReplayMode | None = None  # only on cases made from a recording
    quarantined: bool = False
    source_call_id: str | None = None  # the production call this case was promoted from
    origin_findings: list[Finding] = []  # what the judge found in that call


class CharacterOut(BaseModel):
    id: CharacterId
    name: str
    description: str


class CharacterList(BaseModel):
    characters: list[CharacterOut]


class PromoteResult(BaseModel):
    created: bool  # false when the call had already been promoted
    scenario: ScenarioOut
    replay_note: str | None = None  # why the case can only be replayed from its script, when that is so


class QuarantineRequest(BaseModel):
    model_config = {"extra": "forbid"}

    quarantined: bool


class ScenarioList(BaseModel):
    scenarios: list[ScenarioOut]


class SimulationRunRequest(BaseModel):
    # generated: the simulator plays the scenario. recorded: pre-recorded calls stand in for it.
    input: Literal["generated", "recorded"] = "generated"
    agent_version: str = Field(..., min_length=1, max_length=64)
    trials: int = Field(default=3, ge=1, le=5)
    scenario_ids: list[int] | None = None
    max_concurrent: int = Field(default=1, ge=1, le=10)  # calls played at once
    spend_cap: float | None = Field(default=None, gt=0)  # stop starting calls beyond this much spend


class RunEstimate(BaseModel):
    calls: int
    cost_low: float
    cost_high: float  # estimates usually come in low, so this is the likely worst case
    seconds: float
    cap_status: Literal["below", "inside", "covers"] | None


class SimulationAccepted(BaseModel):
    run_id: int
    status: Literal["pending"] = "pending"
    call_count: int
    message: str


class ScenarioResult(BaseModel):
    scenario_key: str
    scenario_title: str
    trials: int
    completed: int  # trials where task_completion scored 1
    pass_at_k: bool  # at least one trial completed
    pass_pow_k: bool  # every trial completed: the consistency bar
    judged_passed: int  # trials the rubric judge passed
    errored: int


class SimCallRow(BaseModel):
    call_id: str
    scenario_key: str
    scenario_title: str
    trial: int
    status: str
    passed: bool | None
    task_completed: bool | None
    finding_count: int
    error: str | None


class SimulationRunList(BaseModel):
    runs: list[RunSummary]


class SimulationRunDetail(RunSummary):
    spent: float
    spend_cap: float | None
    skipped_calls: int  # calls never started because the spend cap was reached
    scenarios: list[ScenarioResult]
    calls: list[SimCallRow]
    metric_summary: list[MetricSummary]


class TurnOut(BaseModel):
    index: int
    speaker: str
    text: str
    start: float
    end: float


class ToolCallOut(BaseModel):
    name: str
    arguments: dict[str, Any]
    at: float | None
    wanted: bool  # satisfied an expected call
    forbidden: bool
    mocked: bool = False  # answered by a canned response; the real tool was not run
    response: dict[str, Any] | None = None


class DivergenceOut(BaseModel):
    turn: int  # the customer turn at which the replay and the agent clash
    kind: Literal["talk_over", "late_reply"]
    at: float
    message: str


class SimCallDetail(BaseModel):
    call_id: str
    run_id: int
    case_id: int | None  # the scenario this call played
    build_version: str  # the agent build under test
    repeat_index: int  # which repeat of the case this is
    agent_version: str
    scenario_key: str
    scenario_title: str
    conditions: Conditions
    conditions_check: list[ConditionCheck]
    divergences: list[DivergenceOut]  # strict replay only
    character: CharacterId  # who played the customer
    replay_mode: ReplayMode | None
    persona: str | None
    goal: str | None
    adversarial: bool
    trial: int
    duration_seconds: float | None
    has_recording: bool
    input: str  # generated | recorded
    status: str
    passed: bool | None
    error: str | None
    turns: list[TurnOut]
    tool_calls: list[ToolCallOut]
    expected_tool_calls: list[ToolCallSpec]
    forbidden_tool_calls: list[str]
    findings: list[Finding]
    criteria: list[CriterionOut] | None
    metrics: list[MetricOut]


class ComparisonRow(BaseModel):
    metric: str
    group: str
    method: str
    unit: str
    simulated_mean: float | None
    production_mean: float | None
    delta: float | None  # simulated minus production
    simulated_scored: int
    production_scored: int


class Comparison(BaseModel):
    simulated_run: RunSummary
    production_run: RunSummary
    simulated_pass_rate: float | None
    production_pass_rate: float | None
    rows: list[ComparisonRow]


class CaseComparison(BaseModel):
    scenario_key: str
    scenario_title: str
    baseline_pass_rate: float | None
    candidate_pass_rate: float | None
    change: Literal["regression", "improvement", "unchanged"]
    quarantined: bool


class Unmatched(BaseModel):
    baseline_only: list[str]
    candidate_only: list[str]


class MetricDelta(BaseModel):
    metric: str
    unit: str  # ratio, seconds or count: how to read the three numbers below
    baseline_mean: float
    candidate_mean: float
    delta: float  # candidate minus baseline


class Gate(BaseModel):
    verdict: Literal["pass", "block"]
    reasons: list[str]


class BuildComparison(BaseModel):
    baseline_run: RunSummary
    candidate_run: RunSummary
    cases: list[CaseComparison]
    unmatched: Unmatched
    baseline_pass_rate: float | None
    candidate_pass_rate: float | None
    pass_rate_delta: float | None
    metric_deltas: list[MetricDelta]
    regressions: int
    improvements: int
    rule_version_mismatch: bool
    gate: Gate


class TurnSidecar(BaseModel):
    model_config = {"extra": "forbid"}

    speaker: Literal["customer", "agent"]
    text: str = Field(..., min_length=1)
    start: float = Field(..., ge=0)
    end: float = Field(..., ge=0)


class ToolCallSidecar(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(..., pattern=_NAME)
    arguments: dict[str, Any] = {}
    at: float | None = Field(default=None, ge=0)


class RecordingSidecar(BaseModel):
    """The JSON file beside a recording: what the call was, and what the agent's logs say it did."""

    model_config = {"extra": "forbid"}

    scenario_key: str = Field(..., pattern=_NAME)
    agent_version: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=255)
    audio: str = Field(..., min_length=1)  # a file name beside this JSON
    placeholder_audio: bool = False
    duration_seconds: float | None = Field(default=None, gt=0)
    turns: list[TurnSidecar] | None = None
    tool_calls: list[ToolCallSidecar] = []


class RecordingOut(BaseModel):
    id: int
    scenario_key: str
    agent_version: str
    label: str
    recording_path: str
    placeholder_audio: bool
    duration_seconds: float | None
    has_turns: bool
    tool_call_count: int
    source_file: str


class RecordingList(BaseModel):
    recordings: list[RecordingOut]
    folder: str


class ImportProblem(BaseModel):
    file: str
    problem: str


class ImportResult(BaseModel):
    imported: int
    updated: int
    problems: list[ImportProblem]
