from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

from app.schemas.voice_eval import CriterionOut, Finding, MetricOut, MetricSummary, RunSummary
from app.simulation import ambient

_NAME = r"^[a-z][a-z0-9_]{1,62}$"
_TAG = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
MAX_TAGS = 8


def _check_tags(tags: list[str]) -> list[str]:
    if len(tags) > MAX_TAGS:
        raise ValueError(f"a case can have at most {MAX_TAGS} tags")
    if len(set(tags)) != len(tags):
        raise ValueError("tags must be unique")
    for tag in tags:
        if not _TAG.match(tag):
            raise ValueError(f"tag '{tag}' must start with a lowercase letter, then letters, digits, _ or - (max 32)")
    return tags


Tags = Annotated[list[str], AfterValidator(_check_tags)]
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
    behaviors: list[Literal["interrupts", "silence", "fast", "slow", "changes"]] = []

    ambient: str | None = None  # a recorded clip (app/simulation/ambient/) mixed in at the noise level
    both_ways: bool = False  # the caller hears the bad line too
    accent: Literal["indian", "british", "american", "australian"] | None = None

    @field_validator("ambient")
    @classmethod
    def _known_clip(cls, value: str | None) -> str | None:
        if value is not None and value not in ambient.available():
            raise ValueError(f"ambient must be one of: {', '.join(ambient.available())}")
        return value

    @model_validator(mode="after")
    def _ambient_needs_noise(self) -> Conditions:
        if self.ambient and not self.noise:
            raise ValueError("ambient is mixed in at the noise level: set noise to 1, 2 or 3")
        return self

    @model_validator(mode="after")
    def _one_speed(self) -> Conditions:
        if "fast" in self.behaviors and "slow" in self.behaviors:
            raise ValueError("behaviors cannot include both fast and slow: pick one speed")
        return self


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
    forbidden_tool_calls: list[Annotated[str, Field(pattern=_NAME)]] = []
    mocked_tools: list[MockedTool] = []
    conditions: Conditions = Conditions()
    character: CharacterId = "priya"
    adversarial: bool = False
    tags: Tags = []
    expected_behaviour: str | None = Field(default=None, max_length=2000)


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
    tags: Tags | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> ScenarioPatch:
        if not self.model_fields_set:
            raise ValueError("send at least one of conditions, mocked_tools, character, replay_mode, tags")
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("none of the editable fields can be null")
        return self


class CustomerTurn(BaseModel):
    text: str
    start: float
    end: float
    clip: str | None = None  # the customer's real audio for this turn, relative to the real calls folder
    suspect: bool = False  # the clip looks doubtful (hardly any speech in it)


class RealCallError(BaseModel):
    folder: str
    message: str


class RealCallsImported(BaseModel):
    imported: list[str]  # call ids added
    skipped: list[str]  # call ids that were already there
    errors: list[RealCallError]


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


class DuplicateOf(BaseModel):
    id: int
    key: str
    title: str


class ToolList(BaseModel):
    tools: list[str]
    scope: Literal["call", "logs"]  # the tools one call used, or every tool seen in the voice call logs


class CaseCheck(BaseModel):
    key_taken: bool
    title_taken: bool


class GeneratedCase(ScenarioBase):
    """A case made from text and not saved: the person reviews it, and it is saved only on Save."""

    origin: str | None = None
    duplicate_of: DuplicateOf | None = None  # an existing case this looks like


class GeneratedCases(BaseModel):
    drafts: list[GeneratedCase]
    requested: int
    generated: int
    chunks: int  # how many pieces the text was read in
    shortfall_reason: str | None = None


class GeneratePreviewRequest(BaseModel):
    model_config = {"extra": "forbid"}

    source: Literal["prompt", "knowledge", "description"]
    text: str = Field(..., min_length=1, max_length=200_000)
    count: int = Field(default=4, ge=1, le=20)
    vary: bool = True
    tools: list[Annotated[str, Field(pattern=_NAME)]] = []  # the tools the agent has, so cases can name them


class ScenarioBatch(BaseModel):
    model_config = {"extra": "forbid"}

    scenarios: list[ScenarioBase] = Field(..., min_length=1, max_length=50)


class PromoteEdits(BaseModel):
    """What a person may change in a call's preview before saving; anything left out keeps the generated value."""

    model_config = {"extra": "forbid"}

    call_id: str = Field(..., min_length=1)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    persona: str | None = Field(default=None, min_length=1)
    goal: str | None = Field(default=None, min_length=1)
    user_script: list[str] | None = Field(default=None, min_length=1)
    expected_tool_calls: list[ToolCallSpec] | None = None
    forbidden_tool_calls: list[Annotated[str, Field(pattern=_NAME)]] | None = None
    mocked_tools: list[MockedTool] | None = None
    conditions: Conditions | None = None
    character: CharacterId | None = None
    replay_mode: ReplayMode | None = None
    tags: Tags | None = None
    expected_behaviour: str | None = Field(default=None, max_length=2000)


class PromoteBatchRequest(BaseModel):
    # Items are checked one by one, so one bad item fails alone instead of failing the whole request.
    items: list[dict[str, Any]] = Field(..., min_length=1, max_length=100)


class PromoteBatchItem(BaseModel):
    call_id: str
    status: Literal["created", "existing", "failed"]
    reason: str | None = None
    scenario: ScenarioOut | None = None


class PromoteBatchResult(BaseModel):
    results: list[PromoteBatchItem]


class PreviewBatchRequest(BaseModel):
    model_config = {"extra": "forbid"}

    call_ids: list[str] = Field(..., min_length=1, max_length=100)


class CallCasePreview(BaseModel):
    title: str
    goal: str
    persona: str
    user_script: list[str]
    origin_findings: list[Finding] = []
    expected_behaviour: str | None = None  # pre-filled from what the judge found
    replay_mode: ReplayMode
    strict_available: bool  # the recording gave timing for every customer turn
    replay_note: str | None = None
    tool_names: list[str] = []  # the tools this call used


class CallPreviewItem(BaseModel):
    call_id: str
    status: Literal["new", "existing", "failed"]
    reason: str | None = None
    existing_case_id: int | None = None
    preview: CallCasePreview | None = None


class CallPreviews(BaseModel):
    items: list[CallPreviewItem]


class PromoteResult(BaseModel):
    created: bool  # false when the call had already been promoted
    scenario: ScenarioOut
    replay_note: str | None = None  # why the case can only be replayed from its script, when that is so


class QuarantineRequest(BaseModel):
    model_config = {"extra": "forbid"}

    quarantined: bool


class ScenarioList(BaseModel):
    scenarios: list[ScenarioOut]


class DraftOut(ScenarioOut):
    origin: str | None = None  # where the generated case came from


class DraftList(BaseModel):
    drafts: list[DraftOut]


class GenerateRequest(BaseModel):
    model_config = {"extra": "forbid"}

    # the agent prompt or its rules, a knowledge-base article, or a free description of what to test
    source: Literal["prompt", "knowledge", "description"]
    text: str = Field(..., min_length=1, max_length=8000)
    count: int = Field(default=4, ge=1, le=8)
    vary: bool = True  # spread the drafts over the voice characters and line conditions


class ApproveRequest(BaseModel):
    model_config = {"extra": "forbid"}

    ids: list[int] = Field(..., min_length=1, max_length=100)


class SuiteOut(BaseModel):
    name: str
    count: int
    built_in: bool


class SuiteList(BaseModel):
    suites: list[SuiteOut]


_SETTING_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
MAX_SETTINGS = 20
SettingValue = str | int | float | bool


def _check_settings(settings: dict[str, SettingValue]) -> dict[str, SettingValue]:
    if len(settings) > MAX_SETTINGS:
        raise ValueError(f"a build can pin at most {MAX_SETTINGS} settings")
    for key in settings:
        if not _SETTING_KEY.match(key):
            raise ValueError(f"setting '{key}' must be a lowercase slug: letters, digits and _, starting with a letter")
    return settings


class BuildSnapshotIn(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=20000)
    model: str | None = Field(default=None, min_length=1, max_length=64)
    settings: Annotated[dict[str, SettingValue], AfterValidator(_check_settings)] = {}


class BuildSnapshotOut(BuildSnapshotIn):
    pass


class BuildOut(BaseModel):
    version: str
    snapshot: BuildSnapshotOut | None
    run_count: int


class BuildList(BaseModel):
    builds: list[BuildOut]


DEFAULT_AGENT_VERSION = "agent-v1"
MAX_TRIALS = 10


class SimulationRunRequest(BaseModel):
    # generated: the simulator plays the scenario. recorded: pre-recorded calls stand in for it.
    input: Literal["generated", "recorded"] = "generated"
    # Versions are not compared yet, so setup does not ask: a run takes this fixed label. A recorded run names the
    # version its recordings were made for.
    agent_version: str = Field(default=DEFAULT_AGENT_VERSION, min_length=1, max_length=64)
    trials: int = Field(default=3, ge=1, le=MAX_TRIALS)
    scenario_ids: list[int] | None = None
    suite: str | None = None  # every case in this suite; not combinable with scenario_ids
    max_concurrent: int = Field(default=1, ge=1)  # calls played at once; the server checks its configured maximum
    spend_cap: float | None = Field(default=None, gt=0)  # stop starting calls beyond this much spend


class RunEstimate(BaseModel):
    calls: int
    cost_low: float
    cost_high: float  # estimates usually come in low, so this is the likely worst case
    seconds: float
    cap_status: Literal["below", "inside", "covers"] | None
    # past_calls: worked out from what the same case (or, failing that, the same character) cost and took before.
    basis: Literal["flat", "past_calls"] = "flat"
    past_calls: int = 0  # how many earlier calls the estimate rests on


class Check(BaseModel):
    key: str
    name: str
    ok: bool
    reason: str


class Limits(BaseModel):
    max_concurrent: int
    max_trials: int


class Preflight(BaseModel):
    ok: bool
    checks: list[Check]
    limits: Limits


class ContinueRequest(BaseModel):
    spend_cap: float | None = Field(default=None, gt=0)  # None lifts the cap


class RunAction(BaseModel):
    run_id: int
    status: str
    call_count: int  # calls this action plays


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


class ReviewRequest(BaseModel):
    model_config = {"extra": "forbid"}

    verdict: Literal["pass", "fail"]
    reason: str | None = Field(None, max_length=120)  # why the scorer was overruled
    note: str | None = Field(None, max_length=2000)


class HumanReview(BaseModel):
    verdict: Literal["pass", "fail"]
    agree: bool  # the person's verdict equals the scorer's
    reason: str | None
    note: str | None
    reviewed_at: datetime


class SimCallRow(BaseModel):
    call_id: str
    scenario_key: str
    scenario_title: str
    trial: int
    status: str
    passed: bool | None
    human_verdict: Literal["pass", "fail"] | None = None
    task_completed: bool | None
    finding_count: int
    error: str | None
    stage: str = "queued"
    error_class: str | None = None
    cost: float | None = None
    elapsed_seconds: float | None = None


class ErrorGroup(BaseModel):
    error_class: str
    label: str
    count: int


class SimulationRunList(BaseModel):
    runs: list[RunSummary]


class SimulationRunDetail(RunSummary):
    spent: float
    spend_cap: float | None
    skipped_calls: int  # calls never started because the spend cap was reached
    cancelled_calls: int = 0  # calls never started because the run was stopped
    retryable_calls: int = 0  # errored calls "Retry" would play again
    unplayed_calls: int = 0  # calls with no verdict yet (a resumed run plays these)
    error_groups: list[ErrorGroup] = []
    reviewed_calls: int = 0  # calls a person has given a verdict on
    overruled_calls: int = 0  # of those, where the person disagreed with the scorer
    scenarios: list[ScenarioResult]
    calls: list[SimCallRow]
    metric_summary: list[MetricSummary]
    build_snapshot: BuildSnapshotOut | None = None  # the build as it was when this run started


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
    end_reason: str | None = None  # live calls: goal_reached | replay_finished | max_length | stuck | agent_ended
    agent_interrupts: int = 0  # live calls: times the agent reported being interrupted by the caller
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
    human: HumanReview | None = None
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
    human_involved: bool = False  # a person's decision exists on at least one call of this case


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


class FieldChange(BaseModel):
    field: str
    before: str | None
    after: str | None


class PromptLine(BaseModel):
    kind: Literal["ctx", "add", "del"]
    text: str


class BuildChanges(BaseModel):
    baseline_pinned: bool
    candidate_pinned: bool
    fields: list[FieldChange]  # only the model and settings that differ
    prompt_diff: list[PromptLine]  # empty unless both runs pinned a snapshot
    identical: bool  # both pinned, and nothing differs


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
    use_human: bool = True  # pass rates and the gate count a person's decision over the scorer's
    baseline_overruled: int = 0  # calls where a person overruled the scorer
    candidate_overruled: int = 0
    changes: BuildChanges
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
