"""Operations traced as one unit of work (ADR 0023): an Ask, a spoken answer, a check of an
Utterance for Claims, an export. Every model request made inside one is grouped under it, and
every operation of a meeting shares the meeting as its session.

Like logging, tracing is cross-cutting, so domain code reaches it here rather than through a
protocol of each module's own: `with operation("answer-ask", meeting_id=…) as traced:`. Nothing
is traced until `app.main` installs a `Tracer` (`llm.LangfuseTracer`); until then, and in
tests, `operation` does nothing. Run an operation inside a coroutine, never around a `yield`.

What a guardrail does inside an operation is told to `current()`, wherever the code is: a
count, a note, a score. Never words: those stay in what the operation is given as its input
and output.
"""

from collections.abc import Generator, Mapping
from contextlib import AbstractContextManager, contextmanager, nullcontext
from contextvars import ContextVar
from typing import Protocol
from uuid import UUID


class Operation:
    """What a tracer's operation records; this one, for when nothing is traced, records nothing."""

    def output(self, value: str | Mapping[str, object]) -> None:
        """What the operation came to, for a reviewer at a glance (an answer, counts)."""

    def count(self, name: str) -> None:
        """One more of `name` in the operation's metadata (`sentences_dropped.machinery`)."""

    def note(self, name: str, value: float | bool) -> None:
        """`name` in the operation's metadata is `value` (`judge_ms`)."""

    def score(self, name: str, value: float) -> None:
        """A score on the operation's trace (`guardrail.sentence_dropped`), for rates over
        time."""


class Tracer(Protocol):
    def operation(
        self,
        name: str,
        *,
        meeting_id: UUID | None,
        user_id: UUID | None,
        input: str | Mapping[str, object] | None,
        metadata: Mapping[str, str | int | bool] | None,
    ) -> AbstractContextManager[Operation]:
        """`name` is fixed and verb first (`answer-ask`), like a model request's task. Text in
        `input` and `output` is a person's words and must reach no vendor unredacted."""
        ...


_tracer: Tracer | None = None
_UNTRACED = Operation()
_current: ContextVar[Operation | None] = ContextVar("operation", default=None)


def install(tracer: Tracer | None) -> None:
    """The process's tracer, or None for none; `app.main` calls this once per app."""
    global _tracer
    _tracer = tracer


@contextmanager
def operation(
    name: str,
    *,
    meeting_id: UUID | None = None,
    user_id: UUID | None = None,
    input: str | Mapping[str, object] | None = None,
    metadata: Mapping[str, str | int | bool] | None = None,
) -> Generator[Operation]:
    tracing = nullcontext(_UNTRACED)
    if _tracer:
        tracing = _tracer.operation(
            name, meeting_id=meeting_id, user_id=user_id, input=input, metadata=metadata
        )
    with tracing as traced:
        token = _current.set(traced)
        try:
            yield traced
        finally:
            _current.reset(token)


def current() -> Operation:
    """The operation the caller runs in; outside one, an operation that records nothing."""
    return _current.get() or _UNTRACED
