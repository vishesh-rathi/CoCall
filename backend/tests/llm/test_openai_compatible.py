import asyncio
import json
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.llm import ModelError
from app.llm.openai_compatible import OpenAICompatibleModel


class Verdict(BaseModel):
    label: str
    confidence: float


def a_completion(
    content: str | None, finish_reason: str = "stop", **message: Any
) -> dict[str, Any]:
    return {
        "id": "gen-1",
        "object": "chat.completion",
        "created": 0,
        "model": "anthropic/claude-sonnet-5.5",
        "choices": [
            {
                "index": 0,
                "finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content, **message},
            }
        ],
    }


class FakeOpenRouter:
    def __init__(self, status: int, reply: dict[str, Any]) -> None:
        self.status = status
        self.reply = reply
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.status, json=self.reply)

    def model(self) -> OpenAICompatibleModel:
        settings = Settings(openrouter_api_key=SecretStr("configured-key"), llm_model="vendor/m-1")
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(self.handle))
        return OpenAICompatibleModel.from_settings(settings, http_client=client)


@pytest.fixture(autouse=True)
def ambient_openai_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Someone else's OpenAI settings in the environment must never be used."""
    monkeypatch.setenv("OPENAI_BASE_URL", "https://ambient.example")
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-key")


async def ask(model: OpenAICompatibleModel) -> Verdict:
    return await model.answer(
        task="a-task",
        system="Be precise.",
        prompt="Judge this",
        schema=Verdict,
        max_output_tokens=500,
    )


async def test_answers_with_the_validated_schema_from_the_configured_model_and_key() -> None:
    openrouter = FakeOpenRouter(200, a_completion('{"label": "supported", "confidence": 0.9}'))

    verdict = await ask(openrouter.model())

    assert verdict == Verdict(label="supported", confidence=0.9)
    (request,) = openrouter.requests
    assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer configured-key"
    body = json.loads(request.content)
    assert body["model"] == "vendor/m-1"
    assert body["max_tokens"] == 500
    assert body["messages"] == [
        {"role": "system", "content": "Be precise."},
        {"role": "user", "content": "Judge this"},
    ]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["provider"] == {"require_parameters": True, "data_collection": "deny", "zdr": True}
    # Newer models reject sampling knobs, and require_parameters would then find no provider.
    assert "temperature" not in body


async def test_an_answer_outside_the_schema_is_a_model_error() -> None:
    openrouter = FakeOpenRouter(200, a_completion('{"label": "supported"}'))

    with pytest.raises(ModelError, match="Verdict"):
        await ask(openrouter.model())


async def test_a_refusal_is_a_model_error() -> None:
    openrouter = FakeOpenRouter(200, a_completion(None, refusal="I can't help with that."))

    with pytest.raises(ModelError, match="refused"):
        await ask(openrouter.model())


async def test_output_cut_off_at_the_token_limit_fails_loudly() -> None:
    openrouter = FakeOpenRouter(200, a_completion('{"label": "sup', finish_reason="length"))

    with pytest.raises(ModelError, match="cut off"):
        await ask(openrouter.model())


async def test_a_refused_request_is_a_model_error() -> None:
    error = {"error": {"code": 400, "message": "vendor/m-1 is not a valid model ID"}}
    openrouter = FakeOpenRouter(400, error)

    with pytest.raises(ModelError, match="not a valid model"):
        await ask(openrouter.model())


@pytest.mark.parametrize(
    "reply", [{"error": {"code": 502, "message": "Provider returned error"}}, "<html>"]
)
async def test_a_reply_without_a_completion_is_a_model_error(reply: Any) -> None:
    with pytest.raises(ModelError, match="no completion"):
        await ask(FakeOpenRouter(200, reply).model())


async def test_an_answer_that_never_comes_is_given_up_once() -> None:
    requests: list[httpx2.Request] = []

    async def hangs(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        await asyncio.sleep(30)
        raise AssertionError("not reached")

    model = OpenAICompatibleModel.from_settings(
        Settings(openrouter_api_key=SecretStr("configured-key")),
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(hangs)),
        timeout_s=0.05,
    )

    with pytest.raises(ModelError, match="took over"):
        await ask(model)
    assert len(requests) == 1


async def test_a_model_other_than_the_default_can_be_chosen() -> None:
    openrouter = FakeOpenRouter(200, a_completion('{"label": "supported", "confidence": 0.9}'))
    settings = Settings(openrouter_api_key=SecretStr("configured-key"), llm_model="vendor/m-1")
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(openrouter.handle))
    model = OpenAICompatibleModel.from_settings(
        settings, model_id="vendor/fast", http_client=client
    )

    await ask(model)

    assert json.loads(openrouter.requests[0].content)["model"] == "vendor/fast"


async def test_the_reasoning_effort_is_sent_only_when_one_is_chosen() -> None:
    openrouter = FakeOpenRouter(200, a_completion('{"label": "supported", "confidence": 0.9}'))
    settings = Settings(openrouter_api_key=SecretStr("configured-key"))
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(openrouter.handle))

    await ask(OpenAICompatibleModel.from_settings(settings, http_client=client, effort="minimal"))
    await ask(OpenAICompatibleModel.from_settings(settings, http_client=client))

    chosen, default = (json.loads(request.content) for request in openrouter.requests)
    assert chosen["reasoning"] == {"effort": "minimal"}
    assert chosen["provider"]["zdr"] is True
    assert "reasoning" not in default


def a_stream(*deltas: str, finish_reason: str = "stop") -> bytes:
    """OpenRouter's server-sent events for a streamed completion, as the SDK reads them."""

    def chunk(delta: dict[str, Any], finish: str | None) -> str:
        body = {
            "id": "gen-1",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "vendor/m-1",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        return f"data: {json.dumps(body)}\n\n"

    events = [": OPENROUTER PROCESSING\n\n", chunk({"role": "assistant", "content": ""}, None)]
    events += [chunk({"content": delta}, None) for delta in deltas]
    events += [chunk({}, finish_reason), "data: [DONE]\n\n"]
    return "".join(events).encode()


class FakeStreamingOpenRouter(FakeOpenRouter):
    def __init__(self, status: int, body: bytes) -> None:
        super().__init__(status, {})
        self.body = body

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx2.Response(self.status, json={"error": {"message": "overloaded"}})
        return httpx2.Response(
            200, content=self.body, headers={"content-type": "text/event-stream"}
        )


async def streamed(model: OpenAICompatibleModel) -> list[str]:
    return [
        delta
        async for delta in model.stream(
            task="a-task", system="Speak briefly.", prompt="What was agreed?", max_output_tokens=300
        )
    ]


async def test_streams_plain_text_as_it_is_written() -> None:
    openrouter = FakeStreamingOpenRouter(200, a_stream("Delivery is ", "on the ", "fifth."))

    deltas = await streamed(openrouter.model())

    assert "".join(deltas) == "Delivery is on the fifth."
    (request,) = openrouter.requests
    body = json.loads(request.content)
    assert body["stream"] is True
    assert body["model"] == "vendor/m-1"
    assert body["max_tokens"] == 300
    assert "response_format" not in body
    assert body["provider"] == {"require_parameters": True, "data_collection": "deny", "zdr": True}
    assert body["messages"][0] == {"role": "system", "content": "Speak briefly."}


async def test_a_streamed_answer_cut_off_by_the_length_limit_fails() -> None:
    openrouter = FakeStreamingOpenRouter(200, a_stream("Delivery is", finish_reason="length"))

    with pytest.raises(ModelError, match="cut off"):
        await streamed(openrouter.model())


async def test_a_failed_stream_request_raises_model_error() -> None:
    openrouter = FakeStreamingOpenRouter(400, b"")

    with pytest.raises(ModelError, match="OpenRouter"):
        await streamed(openrouter.model())


async def test_streaming_without_a_key_fails_loudly() -> None:
    model = OpenAICompatibleModel.from_settings(Settings(openrouter_api_key=SecretStr("")))

    with pytest.raises(ModelError, match="OPENROUTER_API_KEY"):
        await streamed(model)
