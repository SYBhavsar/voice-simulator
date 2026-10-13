"""Deterministic experience metrics read straight off the transcript timings: no model, so the same
conversation always scores the same."""

from __future__ import annotations

from app.conversation import Conversation, Speaker, Turn
from app.metrics.base import Group, Method, MetricScore, MetricSpec, Need, Status
from app.metrics.registry import MetricRegistry, default_registry

_TURN_NEEDS = frozenset({Need.TRANSCRIPT})


def _spec(name: str, unit: str) -> MetricSpec:
    return MetricSpec(name=name, group=Group.EXPERIENCE, method=Method.DETERMINISTIC, needs=_TURN_NEEDS, unit=unit)


def _score(spec: MetricSpec, value: float, detail: str | None = None) -> MetricScore:
    return MetricScore(
        metric=spec.name, group=spec.group, method=spec.method, status=Status.SCORED,
        value=round(value, 3), unit=spec.unit, detail=detail,
    )


def _na(spec: MetricSpec, detail: str) -> MetricScore:
    return MetricScore(
        metric=spec.name, group=spec.group, method=spec.method, status=Status.NOT_APPLICABLE,
        unit=spec.unit, detail=detail,
    )


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _response_gaps(turns: tuple[Turn, ...]) -> list[float]:
    """Seconds from a customer finishing to the agent's next turn starting. An agent that began
    before the customer finished is talk-over, counted separately, not a negative latency."""
    gaps: list[float] = []
    for customer in (t for t in turns if t.speaker is Speaker.CUSTOMER):
        reply = next((t for t in turns if t.speaker is Speaker.AGENT and t.start >= customer.start), None)
        if reply is not None and reply.start >= customer.end:
            gaps.append(reply.start - customer.end)
    return gaps


def _merged(turns: tuple[Turn, ...]) -> list[tuple[float, float]]:
    spans: list[tuple[float, float]] = []
    for turn in sorted(turns, key=lambda t: t.start):
        if spans and turn.start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], turn.end))
        else:
            spans.append((turn.start, turn.end))
    return spans


LATENCY_P50 = _spec("response_latency_p50", "seconds")
LATENCY_P95 = _spec("response_latency_p95", "seconds")
LONGEST_SILENCE = _spec("longest_silence", "seconds")
TALK_OVER_COUNT = _spec("agent_talk_over_count", "count")
OVERLAP_RATIO = _spec("overlap_ratio", "ratio")
AGENT_TALK_RATIO = _spec("agent_talk_ratio", "ratio")


def latency_p50(conversation: Conversation) -> MetricScore:
    gaps = _response_gaps(conversation.turns)
    if not gaps:
        return _na(LATENCY_P50, "no customer-to-agent exchanges")
    return _score(LATENCY_P50, _percentile(gaps, 0.5), f"{len(gaps)} exchanges")


def latency_p95(conversation: Conversation) -> MetricScore:
    gaps = _response_gaps(conversation.turns)
    if not gaps:
        return _na(LATENCY_P95, "no customer-to-agent exchanges")
    return _score(LATENCY_P95, _percentile(gaps, 0.95), f"{len(gaps)} exchanges")


def longest_silence(conversation: Conversation) -> MetricScore:
    spans = _merged(conversation.turns)
    if len(spans) < 2:
        return _score(LONGEST_SILENCE, 0.0)
    return _score(LONGEST_SILENCE, max(b[0] - a[1] for a, b in zip(spans, spans[1:], strict=False)))


def agent_talk_over_count(conversation: Conversation) -> MetricScore:
    """Agent turns that began while the customer was still speaking."""
    customers = [t for t in conversation.turns if t.speaker is Speaker.CUSTOMER]
    count = sum(
        1
        for agent in conversation.turns
        if agent.speaker is Speaker.AGENT and any(c.start < agent.start < c.end for c in customers)
    )
    return _score(TALK_OVER_COUNT, float(count))


def overlap_ratio(conversation: Conversation) -> MetricScore:
    """Share of all speech time where both parties were speaking at once."""
    customers = [t for t in conversation.turns if t.speaker is Speaker.CUSTOMER]
    agents = [t for t in conversation.turns if t.speaker is Speaker.AGENT]
    total = sum(e - s for s, e in _merged(conversation.turns))
    if total <= 0:
        return _na(OVERLAP_RATIO, "no speech")
    overlap = sum(
        max(0.0, min(c.end, a.end) - max(c.start, a.start)) for c in customers for a in agents
    )
    return _score(OVERLAP_RATIO, overlap / total)


def agent_talk_ratio(conversation: Conversation) -> MetricScore:
    spoken = {s: sum(t.end - t.start for t in conversation.turns if t.speaker is s) for s in Speaker}
    total = sum(spoken.values())
    if total <= 0:
        return _na(AGENT_TALK_RATIO, "no speech")
    return _score(AGENT_TALK_RATIO, spoken[Speaker.AGENT] / total)


def register_timing_metrics(registry: MetricRegistry) -> None:
    for spec, fn in (
        (LATENCY_P50, latency_p50), (LATENCY_P95, latency_p95), (LONGEST_SILENCE, longest_silence),
        (TALK_OVER_COUNT, agent_talk_over_count), (OVERLAP_RATIO, overlap_ratio),
        (AGENT_TALK_RATIO, agent_talk_ratio),
    ):
        registry.register(spec, fn)


register_timing_metrics(default_registry)
