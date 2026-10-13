"""The metric catalogue and the engine that runs whichever metrics a conversation can support."""

from __future__ import annotations

from app.conversation import Conversation
from app.metrics.base import MetricFn, MetricScore, MetricSpec, Status, available


class MetricRegistry:
    def __init__(self) -> None:
        self._specs: dict[str, MetricSpec] = {}
        self._fns: dict[str, MetricFn] = {}

    def register(self, spec: MetricSpec, fn: MetricFn) -> None:
        if spec.name in self._specs:
            raise ValueError(f"metric already registered: {spec.name}")
        self._specs[spec.name] = spec
        self._fns[spec.name] = fn

    def specs(self) -> list[MetricSpec]:
        return list(self._specs.values())

    def run(self, conversation: Conversation, only: set[str] | None = None) -> list[MetricScore]:
        """Score the conversation. A metric whose inputs are missing yields ``not_applicable``
        instead of a guess, which is how one catalogue serves both simulated and recorded calls."""
        have = available(conversation)
        scores: list[MetricScore] = []
        for name, spec in self._specs.items():
            if only is not None and name not in only:
                continue
            missing = sorted(n.value for n in spec.needs - have)
            if missing:
                scores.append(
                    MetricScore(
                        metric=name, group=spec.group, method=spec.method, status=Status.NOT_APPLICABLE,
                        unit=spec.unit, detail=f"missing: {', '.join(missing)}",
                    )
                )
                continue
            scores.append(self._fns[name](conversation))
        return scores


default_registry = MetricRegistry()
