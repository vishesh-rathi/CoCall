"""Tracing of every model request to Langfuse (ADR 0023).

Each request to a model, a structured answer, a stream or a decision, is one Langfuse
generation named after its task (`judge-claim`, `speak-answer`), carrying the model, its input
and output, token usage and its cost where the provider reports one. Tracing happens inside the
adapters, after redaction (ADR 0017), so Langfuse gets exactly the text the provider
gets, placeholders and all.
Without both keys, `langfuse_from_settings` gives None and nothing is traced.

Everything exported passes one mask (`privacy.masked`), set on the client: operation inputs
and outputs, metadata, error messages. A model request is already redacted, so the mask passes
it as it is.

Each generation carries what the wrappers around the adapter noted about its request
(`noted`): the privacy policy's version, what was redacted and what the egress check caught,
by kind, and how long redaction took. Never a value.

`LangfuseTracer` is the `core.tracing.Tracer`: each operation is the root span of one trace,
the meeting its session and the signed-in person its user, and the requests made inside it
nest under it. Counts and scores of what the guardrails did are added to it as they happen.
"""

from collections import Counter
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any
from uuid import UUID

from langfuse import Langfuse, LangfuseGeneration, LangfuseSpan, propagate_attributes
from openai.types import CompletionUsage

from app.core.config import Settings
from app.core.tracing import Operation
from app.llm.model import ModelError
from app.privacy import POLICY, masked


def langfuse_from_settings(settings: Settings) -> Langfuse | None:
    secret_key = settings.langfuse_secret_key.get_secret_value()
    if not (settings.langfuse_public_key and secret_key):
        return None
    return Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=secret_key,
        base_url=settings.langfuse_base_url,
        environment=settings.app_env,
        mask=mask,
    )


def mask(*, data: Any, **_: Any) -> Any:
    """Langfuse's mask: whatever is exported, redacted for telemetry (ADR 0023)."""
    return masked(data)


_notes: ContextVar[Mapping[str, object]] = ContextVar(
    "request_notes", default=MappingProxyType({"policy_version": POLICY.version})
)


@contextmanager
def noted(notes: Mapping[str, object]) -> Generator[None]:
    """What a wrapper knows about the request it passes on, for the generation the adapter
    records inside this block. Wrap only an await, never a `yield`."""
    token = _notes.set(notes)
    try:
        yield
    finally:
        _notes.reset(token)


class Generation:
    """One model request as a Langfuse generation; inert when tracing is off. Started when the
    request goes out, ended exactly once by `answered` or `failed`."""

    def __init__(
        self,
        langfuse: Langfuse | None,
        *,
        task: str,
        model_id: str,
        input: object,
        model_parameters: Mapping[str, int] | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> None:
        self._observation: LangfuseGeneration | None = None
        self._first_output_at: datetime | None = None
        if langfuse is None:
            return
        self._observation = langfuse.start_observation(
            as_type="generation",
            name=task,
            model=model_id,
            input=input,
            model_parameters=dict(model_parameters or {}),
            metadata={**_notes.get(), **(metadata or {})},
        )

    def first_output(self) -> None:
        """The first streamed text arrived: Langfuse shows time to first token from it."""
        if self._first_output_at is None:
            self._first_output_at = datetime.now(UTC)

    def answered(
        self,
        output: object,
        usage: CompletionUsage | None = None,
        metadata: Mapping[str, object] | None = None,
        *,
        tokens: Mapping[str, int] | None = None,
        cost: float | None = None,
    ) -> None:
        """`usage` as the chat completions API reports it; `tokens` and `cost` (USD) from any
        other endpoint."""
        if self._observation is None:
            return
        self._observation.update(
            output=output,
            usage_details=dict(tokens) if tokens else _usage(usage),
            cost_details={"total": cost} if cost is not None else _cost(usage),
            completion_start_time=self._first_output_at,
            metadata=dict(metadata) if metadata else None,
        )
        self._end()

    def failed(self, error: BaseException) -> None:
        """A ModelError says why; anything else is a bug or a cancellation, named by its type."""
        if self._observation is None:
            return
        message = str(error) if isinstance(error, ModelError) else type(error).__name__
        self._observation.update(
            level="ERROR",
            status_message=str(masked(message)),
            completion_start_time=self._first_output_at,
        )
        self._end()

    def _end(self) -> None:
        if self._observation is not None:
            self._observation.end()
            self._observation = None


def _usage(usage: CompletionUsage | None) -> dict[str, int] | None:
    if usage is None:
        return None
    details = {"input": usage.prompt_tokens, "output": usage.completion_tokens}
    if usage.prompt_tokens_details and usage.prompt_tokens_details.cached_tokens:
        details["input_cached_tokens"] = usage.prompt_tokens_details.cached_tokens
    if usage.completion_tokens_details and usage.completion_tokens_details.reasoning_tokens:
        details["output_reasoning_tokens"] = usage.completion_tokens_details.reasoning_tokens
    return details


def _cost(usage: CompletionUsage | None) -> dict[str, float] | None:
    """What the provider billed, in USD, if it says (OpenRouter does): better than Langfuse's
    estimate, which can't price every model."""
    extra: dict[str, Any] = (usage.model_extra or {}) if usage else {}
    cost = extra.get("cost")
    return {"total": float(cost)} if isinstance(cost, int | float) else None


class LangfuseTracer:
    """Each operation a Langfuse trace: a root span, with the meeting as session (ADR 0023)."""

    def __init__(self, langfuse: Langfuse) -> None:
        self._langfuse = langfuse

    @contextmanager
    def operation(
        self,
        name: str,
        *,
        meeting_id: UUID | None,
        user_id: UUID | None,
        input: str | Mapping[str, object] | None,
        metadata: Mapping[str, str | int | bool] | None,
    ) -> Generator[Operation]:
        # Raised again outside the span: one an error passes through records its message and
        # traceback, which may quote anything, past Langfuse's mask.
        failure: BaseException | None = None
        with (
            self._langfuse.start_as_current_observation(
                as_type="span", name=name, input=input, metadata=dict(metadata or {})
            ) as span,
            propagate_attributes(
                trace_name=name,
                session_id=str(meeting_id) if meeting_id else None,
                user_id=str(user_id) if user_id else None,
            ),
        ):
            try:
                yield _TracedOperation(span)
            except BaseException as error:
                span.update(level="ERROR", status_message=type(error).__name__)
                failure = error
        if failure is not None:
            raise failure


class _TracedOperation(Operation):
    def __init__(self, span: LangfuseSpan) -> None:
        self._span = span
        self._counts = Counter[str]()

    def output(self, value: str | Mapping[str, object]) -> None:
        self._span.update(output=value)

    def count(self, name: str) -> None:
        self._counts[name] += 1
        self._span.update(metadata={name: self._counts[name]})

    def note(self, name: str, value: float | bool) -> None:
        self._span.update(metadata={name: value})

    def score(self, name: str, value: float) -> None:
        self._span.score_trace(name=name, value=value)
