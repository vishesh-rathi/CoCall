import json
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from cocall.config import Settings
from cocall.llm import AnthropicModel, ModelError, TruncatedOutputError

CONFIGURED_BASE = "https://anthropic.cocall.test"


def a_reply(text: str, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


class FakeAnthropic:
    def __init__(self, reply: dict[str, Any]) -> None:
        self.reply = reply
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(200, json=self.reply)

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(self.handle))


def settings() -> Settings:
    return Settings(
        anthropic_api_key=SecretStr("configured-key"),
        anthropic_base_url=CONFIGURED_BASE,
        frontier_model="claude-sonnet-5-5",
    )


@pytest.fixture(autouse=True)
def ambient_anthropic_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Someone else's Anthropic settings in the environment must never be used."""
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://ambient.example")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ambient-key")


async def test_completes_with_the_configured_model_url_and_key_not_the_environment() -> None:
    anthropic = FakeAnthropic(a_reply("Cleaned text"))
    model = AnthropicModel.from_settings(settings(), http_client=anthropic.client())

    text = await model.complete(system="Be precise.", prompt="Clean this", max_output_tokens=500)

    assert text == "Cleaned text"
    (request,) = anthropic.requests
    assert str(request.url) == f"{CONFIGURED_BASE}/v1/messages"
    credentials = {request.headers.get("x-api-key"), request.headers.get("authorization")}
    assert credentials & {"configured-key", "Bearer configured-key"}
    assert "ambient-key" not in str(request.headers)
    body = json.loads(request.content)
    assert body["model"] == "claude-sonnet-5-5"
    assert body["max_tokens"] == 500
    assert body["system"] == "Be precise."
    assert body["messages"] == [{"role": "user", "content": "Clean this"}]


async def test_a_refused_request_is_a_model_error() -> None:
    def refuse(_: httpx2.Request) -> httpx2.Response:
        error = {"type": "invalid_request_error", "message": "model: unknown model"}
        return httpx2.Response(400, json={"type": "error", "error": error})

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(refuse))
    model = AnthropicModel.from_settings(settings(), http_client=client)

    with pytest.raises(ModelError, match="unknown model"):
        await model.complete(system="", prompt="Clean this", max_output_tokens=5)


async def test_output_cut_off_at_the_token_limit_fails_loudly() -> None:
    anthropic = FakeAnthropic(a_reply('[{"index": 0', stop_reason="max_tokens"))
    model = AnthropicModel.from_settings(settings(), http_client=anthropic.client())

    with pytest.raises(TruncatedOutputError):
        await model.complete(system="", prompt="Clean this", max_output_tokens=5)
