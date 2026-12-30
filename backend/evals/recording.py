"""A decision model that remembers its last probability and how long it took, so an eval can run
the app's own gate code (wording, state, redaction) and still see the number behind each yes/no."""

import time
from collections.abc import Mapping

import httpx

from app.core.config import Settings
from app.llm import DecisionModel, Gateway, Role


class Recording:
    def __init__(self, inner: DecisionModel) -> None:
        self._inner = inner
        self.p: float | None = None
        self.latency_ms = 0.0

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        started = time.perf_counter()
        self.p = await self._inner.probability(
            task=task, state=state, instructions=instructions, true=true, false=false
        )
        self.latency_ms = (time.perf_counter() - started) * 1000
        return self.p

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        raise NotImplementedError


def as_in_production(
    recording: Recording, settings: Settings, role: Role, http: httpx.AsyncClient
) -> DecisionModel:
    """`recording` wrapped as the app's Gateway wraps the decision model for `role`, so the
    model sees exactly what it would in production (redacted under the privacy policy)."""
    return Gateway(settings, None, fake_decisions={role: recording}).decisions(role, http)


def threshold_rows(
    positives: list[float], negatives: list[float], thresholds: list[float]
) -> list[tuple[float, int, int]]:
    """For each threshold t: negatives at or above t (false alarms), positives below t (misses)."""
    return [(t, sum(p >= t for p in negatives), sum(p < t for p in positives)) for t in thresholds]


SWEEP = [0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95]
