"""Deterministic accuracy metrics: did the agent do what the scenario required, and nothing it
must not. They need the scenario's expected outcome, so only simulated calls can be scored."""

from __future__ import annotations

from app.conversation import Conversation, ExpectedToolCall, ToolCall
from app.metrics.base import Group, Method, MetricScore, MetricSpec, Need, Status
from app.metrics.registry import MetricRegistry, default_registry

_NEEDS = frozenset({Need.TOOL_CALLS, Need.EXPECTED_OUTCOME})


def _spec(name: str) -> MetricSpec:
    return MetricSpec(name=name, group=Group.ACCURACY, method=Method.DETERMINISTIC, needs=_NEEDS)


TASK_COMPLETION = _spec("task_completion")
TOOL_RECALL = _spec("tool_recall")
TOOL_PRECISION = _spec("tool_precision")


def _score(spec: MetricSpec, value: float, detail: str | None = None) -> MetricScore:
    return MetricScore(
        metric=spec.name, group=spec.group, method=spec.method, status=Status.SCORED,
        value=round(value, 3), unit=spec.unit, detail=detail,
    )


def _matches(expected: ExpectedToolCall, actual: ToolCall) -> bool:
    return actual.name == expected.name and all(
        actual.arguments.get(key) == value for key, value in expected.arguments.items()
    )


def match_tool_calls(expected: tuple[ExpectedToolCall, ...], actual: tuple[ToolCall, ...]) -> list[int | None]:
    """For each expected call, the index of the actual call that satisfied it (each used once), or None."""
    used: set[int] = set()
    matched: list[int | None] = []
    for want in expected:
        hit = next((i for i, call in enumerate(actual) if i not in used and _matches(want, call)), None)
        if hit is not None:
            used.add(hit)
        matched.append(hit)
    return matched


def task_completion(conversation: Conversation) -> MetricScore:
    """1 when every required call was made with the right arguments and no forbidden one was made."""
    matched = match_tool_calls(conversation.expected_tool_calls, conversation.tool_calls)
    missing = [e.name for e, m in zip(conversation.expected_tool_calls, matched, strict=True) if m is None]
    forbidden = sorted({c.name for c in conversation.tool_calls if c.name in conversation.forbidden_tool_calls})
    problems = [f"missing or wrong: {', '.join(missing)}"] if missing else []
    if forbidden:
        problems.append(f"forbidden call made: {', '.join(forbidden)}")
    return _score(TASK_COMPLETION, 0.0 if problems else 1.0, "; ".join(problems) or None)


def tool_recall(conversation: Conversation) -> MetricScore:
    expected = conversation.expected_tool_calls
    if not expected:
        return MetricScore(
            metric=TOOL_RECALL.name, group=TOOL_RECALL.group, method=TOOL_RECALL.method,
            status=Status.NOT_APPLICABLE, unit=TOOL_RECALL.unit, detail="scenario expects no tool calls",
        )
    matched = match_tool_calls(expected, conversation.tool_calls)
    return _score(TOOL_RECALL, sum(m is not None for m in matched) / len(expected))


def tool_precision(conversation: Conversation) -> MetricScore:
    """Share of the agent's calls that were wanted; unwanted extras lower it."""
    actual = conversation.tool_calls
    if not actual:
        return MetricScore(
            metric=TOOL_PRECISION.name, group=TOOL_PRECISION.group, method=TOOL_PRECISION.method,
            status=Status.NOT_APPLICABLE, unit=TOOL_PRECISION.unit, detail="the agent made no tool calls",
        )
    matched = match_tool_calls(conversation.expected_tool_calls, actual)
    return _score(TOOL_PRECISION, len({m for m in matched if m is not None}) / len(actual))


def register_tool_metrics(registry: MetricRegistry) -> None:
    for spec, fn in ((TASK_COMPLETION, task_completion), (TOOL_RECALL, tool_recall), (TOOL_PRECISION, tool_precision)):
        registry.register(spec, fn)


register_tool_metrics(default_registry)
