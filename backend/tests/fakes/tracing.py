"""A tracer that records the operations opened, installed for one test (`traced` fixture)."""

from collections import Counter
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from uuid import UUID

import pytest

from app.core import tracing


@dataclass
class Recorded(tracing.Operation):
    name: str
    meeting_id: UUID | None
    user_id: UUID | None
    input: str | Mapping[str, object] | None
    metadata: Mapping[str, str | int | bool] | None
    outputs: list[str | Mapping[str, object]] = field(
        default_factory=list[str | Mapping[str, object]]
    )
    counts: Counter[str] = field(default_factory=Counter[str])
    notes: dict[str, float | bool] = field(default_factory=dict[str, float | bool])
    scores: list[tuple[str, float]] = field(default_factory=list[tuple[str, float]])

    def output(self, value: str | Mapping[str, object]) -> None:
        self.outputs.append(value)

    def count(self, name: str) -> None:
        self.counts[name] += 1

    def note(self, name: str, value: float | bool) -> None:
        self.notes[name] = value

    def score(self, name: str, value: float) -> None:
        self.scores.append((name, value))


class RecordingTracer:
    def __init__(self) -> None:
        self.operations: list[Recorded] = []

    @contextmanager
    def operation(
        self,
        name: str,
        *,
        meeting_id: UUID | None,
        user_id: UUID | None,
        input: str | Mapping[str, object] | None,
        metadata: Mapping[str, str | int | bool] | None,
    ) -> Generator[tracing.Operation]:
        recorded = Recorded(name, meeting_id, user_id, input, metadata)
        self.operations.append(recorded)
        yield recorded


@pytest.fixture
def traced() -> Generator[RecordingTracer]:
    tracer = RecordingTracer()
    tracing.install(tracer)
    yield tracer
    tracing.install(None)
