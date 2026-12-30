"""Every model request traced to Langfuse (ADR 0023), read back from the spans the SDK exports.

OpenRouter is faked at the HTTP boundary as in `test_openai_compatible`; Langfuse exports to memory.
"""

import json
import re
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import httpx2
import pytest
import respx
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel, SecretStr

from app.core import tracing
from app.core.config import Settings
from app.llm import (
    Langfuse,
    LangfuseTracer,
    ModelError,
    langfuse_from_settings,
)
from app.llm.guardrails import GuardedModel
from app.llm.openai_compatible import OpenAICompatibleModel
from app.llm.openrouter_decisions import OpenRouterDecisions
from app.llm.redaction import RedactingModel
from app.llm.tracing import mask
from app.privacy import POLICY, Audience
from tests.llm.test_openai_compatible import a_completion, a_stream

PHONE = "+91 98765 43210"


class Verdict(BaseModel):
    label: str
    confidence: float


class Traces:
    def __init__(self) -> None:
        self.exporter = InMemorySpanExporter()
        # A key of its own: the SDK keeps one client per public key.
        self.langfuse = Langfuse(
            public_key=f"pk-lf-{uuid4()}",
            secret_key="sk-lf-test",
            base_url="https://langfuse.invalid",
            environment="test",
            tracer_provider=TracerProvider(),
            span_exporter=self.exporter,
            mask=mask,  # as `langfuse_from_settings` sets it
        )

    def only(self) -> ReadableSpan:
        (span,) = self.all()
        return span

    def all(self) -> tuple[ReadableSpan, ...]:
        self.langfuse.flush()
        return self.exporter.get_finished_spans()


@pytest.fixture
def traces() -> Iterator[Traces]:
    traces = Traces()
    yield traces
    traces.langfuse.shutdown()


def attribute(span: ReadableSpan, name: str) -> Any:
    value = (span.attributes or {})[f"langfuse.observation.{name}"]
    return json.loads(value) if isinstance(value, str) and value[:1] in "[{" else value


def metadata(span: ReadableSpan, key: str) -> Any:
    """A metadata value, which the SDK writes JSON-encoded."""
    return json.loads(str((span.attributes or {})[f"langfuse.observation.metadata.{key}"]))


def openrouter_model(langfuse: Langfuse, reply: httpx2.Response) -> OpenAICompatibleModel:
    settings = Settings(openrouter_api_key=SecretStr("or-key"), llm_model="vendor/m-1")
    transport = httpx2.MockTransport(lambda _request: reply)
    return OpenAICompatibleModel.from_settings(
        settings, http_client=httpx2.AsyncClient(transport=transport), langfuse=langfuse
    )


def completed(content: str, **usage: Any) -> httpx2.Response:
    body = a_completion(content)
    body["usage"] = {"prompt_tokens": 40, "completion_tokens": 12, "total_tokens": 52, **usage}
    return httpx2.Response(200, json=body)


async def test_an_answer_is_one_generation_named_after_its_task(traces: Traces) -> None:
    model = openrouter_model(
        traces.langfuse, completed('{"label": "supported", "confidence": 0.9}', cost=0.0021)
    )

    await model.answer(
        task="judge-claim",
        system="Be precise.",
        prompt="Judge this",
        schema=Verdict,
        max_output_tokens=500,
    )

    span = traces.only()
    assert span.name == "judge-claim"
    assert attribute(span, "type") == "generation"
    assert attribute(span, "model.name") == "vendor/m-1"
    assert attribute(span, "input") == [
        {"role": "system", "content": "Be precise."},
        {"role": "user", "content": "Judge this"},
    ]
    assert attribute(span, "output") == {"label": "supported", "confidence": 0.9}
    assert attribute(span, "usage_details") == {"input": 40, "output": 12}
    assert attribute(span, "cost_details") == {"total": 0.0021}
    assert (span.attributes or {})["langfuse.environment"] == "test"


async def test_a_failed_answer_is_traced_as_an_error(traces: Traces) -> None:
    model = openrouter_model(traces.langfuse, httpx2.Response(200, json=a_completion("not json")))

    with pytest.raises(ModelError):
        await model.answer(
            task="judge-claim", system="s", prompt="p", schema=Verdict, max_output_tokens=50
        )

    span = traces.only()
    assert attribute(span, "level") == "ERROR"
    assert "did not match Verdict" in attribute(span, "status_message")


async def test_the_trace_holds_only_the_redacted_request(
    traces: Traces, placeholder_tag: str
) -> None:
    """Langfuse gets what OpenRouter gets, never the identifiers redaction took out (ADR 0017)."""
    placeholder = f"<PHONE_1_{placeholder_tag}>"
    reply = completed(f'{{"label": "call {placeholder}", "confidence": 0.5}}')
    model = GuardedModel(RedactingModel(openrouter_model(traces.langfuse, reply), Audience.PANEL))

    answer = await model.answer(
        task="judge-claim",
        system="s",
        prompt=f"Priya: call me on {PHONE}.",
        schema=Verdict,
        max_output_tokens=50,
    )

    assert answer.label == f"call {PHONE}"
    span = traces.only()
    assert PHONE not in json.dumps(dict(span.attributes or {}))
    assert placeholder in attribute(span, "input")[1]["content"]
    assert metadata(span, "policy_version") == POLICY.version
    assert metadata(span, "redacted") == {"PHONE": 1}
    assert metadata(span, "egress_caught") == {}
    assert isinstance(metadata(span, "redaction_ms"), int)


def stream_reply(*deltas: str) -> httpx2.Response:
    usage = {"prompt_tokens": 30, "completion_tokens": 6, "total_tokens": 36, "cost": 0.0004}
    events = (
        a_stream(*deltas)
        .decode()
        .replace(
            "data: [DONE]",
            "data: "
            + json.dumps(
                {
                    "id": "gen-1",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": "vendor/m-1",
                    "choices": [],
                    "usage": usage,
                }
            )
            + "\n\ndata: [DONE]",
        )
    )
    return httpx2.Response(
        200, content=events.encode(), headers={"content-type": "text/event-stream"}
    )


async def test_a_stream_is_traced_with_all_it_wrote_and_its_usage(traces: Traces) -> None:
    model = openrouter_model(traces.langfuse, stream_reply("Delivery is ", "on the fifth."))

    said = [
        delta
        async for delta in model.stream(
            task="speak-answer", system="s", prompt="p", max_output_tokens=300
        )
    ]

    assert said == ["Delivery is ", "on the fifth."]
    span = traces.only()
    assert span.name == "speak-answer"
    assert attribute(span, "output") == "Delivery is on the fifth."
    assert attribute(span, "usage_details") == {"input": 30, "output": 6}
    assert attribute(span, "cost_details") == {"total": 0.0004}
    assert "langfuse.observation.completion_start_time" in (span.attributes or {})


async def test_a_stream_closed_early_is_traced_with_what_was_said(traces: Traces) -> None:
    model = openrouter_model(traces.langfuse, stream_reply("One. ", "Two. ", "Three. "))
    stream = model.stream(task="speak-answer", system="s", prompt="p", max_output_tokens=300)

    assert await anext(stream) == "One. "
    await stream.aclose()  # type: ignore[attr-defined]

    span = traces.only()
    assert attribute(span, "output") == "One. "
    assert attribute(span, "metadata.stopped_early") == "true"


@respx.mock
async def test_a_decision_is_traced_with_its_probability_and_tokens(traces: Traces) -> None:
    respx.post("https://openrouter.ai/api/alpha/decisions").mock(
        return_value=httpx.Response(
            200,
            json={
                "answers": {"q": {"type": "noul", "noul": 0.83}},
                "usage": {"input_tokens": 9, "output_tokens": 1},
            },
        )
    )
    decisions = OpenRouterDecisions(
        httpx.AsyncClient(), "or-key", "liquid/d1.3-ultra", langfuse=traces.langfuse
    )

    await decisions.probability(
        task="gate-claim", state="Ravi: 30 lakh.", instructions="Claim?", true="t", false="f"
    )

    span = traces.only()
    assert span.name == "gate-claim"
    assert attribute(span, "model.name") == "liquid/d1.3-ultra"
    assert attribute(span, "output") == {"true": 0.83}
    assert attribute(span, "usage_details") == {"input": 9, "output": 1}


def test_nothing_is_traced_without_both_keys() -> None:
    assert langfuse_from_settings(Settings(langfuse_public_key="pk-lf-1")) is None
    assert langfuse_from_settings(Settings(langfuse_secret_key=SecretStr("sk-lf-1"))) is None


async def test_an_operations_requests_share_its_trace_its_meeting_and_its_user(
    traces: Traces, placeholder_tag: str
) -> None:
    model = openrouter_model(traces.langfuse, completed('{"label": "x", "confidence": 1}'))
    meeting_id, user_id = uuid4(), uuid4()

    with LangfuseTracer(traces.langfuse).operation(
        "answer-ask",
        meeting_id=meeting_id,
        user_id=user_id,
        input=f"Is {PHONE} Priya's?",
        metadata={"follow_up": False},
    ) as traced:
        await model.answer(
            task="answer-question", system="s", prompt="p", schema=Verdict, max_output_tokens=50
        )
        traced.output({"answer": f"Yes, {PHONE} is hers."})

    generation, root = sorted(traces.all(), key=lambda span: span.name != "answer-question")
    assert root.name == "answer-ask"
    assert root.context is not None and generation.context is not None
    assert generation.parent is not None and generation.parent.span_id == root.context.span_id
    assert generation.context.trace_id == root.context.trace_id
    for span in (root, generation):
        assert (span.attributes or {})["session.id"] == str(meeting_id)
        assert (span.attributes or {})["user.id"] == str(user_id)
    assert attribute(root, "input") == f"Is <PHONE_1_{placeholder_tag}> Priya's?"
    assert attribute(root, "output") == {"answer": f"Yes, <PHONE_1_{placeholder_tag}> is hers."}


async def test_an_operation_that_fails_is_traced_as_an_error(traces: Traces) -> None:
    with (
        pytest.raises(RuntimeError),
        LangfuseTracer(traces.langfuse).operation(
            "check-utterance", meeting_id=None, user_id=None, input=None, metadata=None
        ),
    ):
        raise RuntimeError("broken")

    span = traces.only()
    assert attribute(span, "level") == "ERROR"
    assert attribute(span, "status_message") == "RuntimeError"


async def test_an_error_leaving_an_operation_takes_nothing_it_quotes_with_it(
    traces: Traces,
) -> None:
    with (
        pytest.raises(RuntimeError, match=re.escape(PHONE)),
        LangfuseTracer(traces.langfuse).operation(
            "answer-ask", meeting_id=None, user_id=None, input=None, metadata=None
        ),
    ):
        raise RuntimeError(f"INSERT failed with parameters ({PHONE})")

    assert "98765" not in traces.only().to_json()


def test_operations_trace_nothing_until_a_tracer_is_installed() -> None:
    tracing.install(None)

    with tracing.operation("answer-ask", input="anything") as traced:
        traced.output("nothing recorded")


async def test_nothing_exported_carries_an_identifier_wherever_it_was(traces: Traces) -> None:
    """One mask over every export (ADR 0023): an operation's input, output and metadata, and an
    error's message, as well as the request itself."""
    model = openrouter_model(traces.langfuse, httpx2.Response(500, json={"error": PHONE}))

    with (
        pytest.raises(ModelError),
        LangfuseTracer(traces.langfuse).operation(
            "answer-ask",
            meeting_id=None,
            user_id=None,
            input={"question": f"Call {PHONE}?"},
            metadata={"asked_by": f"the person on {PHONE}"},
        ) as traced,
    ):
        traced.output(f"Calling {PHONE}")
        traced.note("judge_ms", 12)
        await GuardedModel(RedactingModel(model, Audience.PANEL)).answer(
            task="answer-question",
            system="s",
            prompt=f"Ravi: I'm on {PHONE}.",
            schema=Verdict,
            max_output_tokens=50,
        )

    exported = json.dumps([dict(span.attributes or {}) for span in traces.all()])
    assert "98765" not in exported
    assert "PHONE_" in exported


async def test_an_operation_carries_counts_and_scores_never_words(traces: Traces) -> None:
    with LangfuseTracer(traces.langfuse).operation(
        "answer-in-chat", meeting_id=None, user_id=None, input="q", metadata=None
    ) as traced:
        traced.count("sentences_dropped.machinery")
        traced.count("sentences_dropped.machinery")

    root = next(span for span in traces.all() if span.name == "answer-in-chat")
    assert metadata(root, "sentences_dropped.machinery") == 2
