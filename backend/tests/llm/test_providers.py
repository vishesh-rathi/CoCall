"""Changing who answers model requests is a change of settings, not of code (ADR 0025)."""

import json
import logging
from types import SimpleNamespace
from typing import Any

import httpx
import httpx2
import pytest
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.llm import Gateway, LlmConfigurationError, ModelError, Role, required_llm_keys
from app.llm.decisions import PromptedDecisions
from app.llm.openai_compatible import OpenAICompatibleModel
from app.llm.providers import llm_provider
from tests.llm.test_openai_compatible import Verdict, a_completion, ask

ANSWER = '{"label": "supported", "confidence": 0.9}'
KEYS: dict[str, Any] = {
    "openrouter_api_key": SecretStr("openrouter-key"),
    "gemini_api_key": SecretStr("gemini-key"),
    "nvidia_api_key": SecretStr("nvidia-key"),
    "meshapi_api_key": SecretStr("meshapi-key"),
    "llm_api_key": SecretStr("custom-key"),
}
MODELS: dict[str, Any] = {
    "llm_model": "their-model",
    "llm_effort": "low",
    "llm_fast_model": "their-fast-model",
    "answer_llm_model": "their-model",
    "answer_llm_effort": "",
    "artifact_llm_model": "their-model",
}


def settings_for(provider: str, **more: Any) -> Settings:
    values: dict[str, Any] = {"llm_provider": provider} | KEYS | MODELS | more
    return Settings(**values)


class Service:
    def __init__(self, *contents: str, finish_reason: str = "stop") -> None:
        self._contents = list(contents)
        self._finish_reason = finish_reason
        self.requests: list[httpx2.Request] = []

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        content = self._contents.pop(0)
        return httpx2.Response(200, json=a_completion(content, finish_reason=self._finish_reason))

    def model(self, settings: Settings, **options: Any) -> OpenAICompatibleModel:
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))
        return OpenAICompatibleModel.from_settings(settings, http_client=http, **options)

    @property
    def sent(self) -> dict[str, Any]:
        return json.loads(self.requests[-1].content)


@pytest.mark.parametrize(
    ("provider", "url", "key"),
    [
        ("openrouter", "https://openrouter.ai/api/v1", "openrouter-key"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-key"),
        ("nvidia", "https://integrate.api.nvidia.com/v1", "nvidia-key"),
        ("meshapi", "https://api.meshapi.ai/v1", "meshapi-key"),
        ("custom", "https://llm.example/v1", "custom-key"),
    ],
)
async def test_the_chosen_provider_gets_the_request_with_its_own_key(
    provider: str, url: str, key: str
) -> None:
    service = Service(ANSWER)
    settings = settings_for(provider, llm_base_url="https://llm.example/v1/")

    answer = await ask(service.model(settings))

    assert answer == Verdict(label="supported", confidence=0.9)
    [request] = service.requests
    assert str(request.url) == f"{url}/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {key}"
    assert service.sent["model"] == "their-model"
    assert service.sent["response_format"]["type"] == "json_schema"


async def test_only_openrouter_gets_openrouters_own_parameters() -> None:
    service = Service(ANSWER, ANSWER)

    await ask(service.model(settings_for("openrouter"), effort="low"))
    routed = service.sent
    await ask(service.model(settings_for("gemini"), effort="low"))
    plain = service.sent

    assert routed["reasoning"] == {"effort": "low"}
    assert routed["provider"]["zdr"] is True
    assert plain["reasoning_effort"] == "low"
    assert not {"reasoning", "provider", "usage"} & plain.keys()


async def test_a_model_that_cant_be_held_to_a_schema_is_asked_for_it_and_checked() -> None:
    service = Service(ANSWER, '{"label": "supported"}')
    settings = settings_for("nvidia", llm_structured_output="json_object")

    assert (await ask(service.model(settings))).label == "supported"
    assert service.sent["response_format"] == {"type": "json_object"}
    system = service.sent["messages"][0]["content"]
    assert system.startswith("Be precise.")
    assert '"confidence"' in system
    with pytest.raises(ModelError, match="did not match Verdict"):
        await ask(service.model(settings))


async def test_a_cut_off_answer_is_an_error_in_that_mode_too() -> None:
    service = Service('{"label": "sup', finish_reason="length")

    with pytest.raises(ModelError, match="cut off"):
        await ask(service.model(settings_for("nvidia", llm_structured_output="json_object")))


def test_another_provider_is_refused_until_its_models_are_named() -> None:
    settings = Settings(
        _env_file=None,  # pyright: ignore[reportCallIssue]
        llm_provider="gemini",
        llm_model="gemini-x",
    )

    with pytest.raises(LlmConfigurationError, match="LLM_FAST_MODEL") as raised:
        Gateway(settings, None)
    assert "LLM_MODEL" not in str(raised.value).split(", ")


def test_a_custom_provider_needs_an_address() -> None:
    with pytest.raises(LlmConfigurationError, match="LLM_BASE_URL"):
        llm_provider(settings_for("custom"))


@pytest.mark.parametrize(
    ("chosen", "keys"),
    [
        ({"llm_provider": "openrouter"}, {"OPENROUTER_API_KEY"}),
        ({"llm_provider": "gemini"}, {"GEMINI_API_KEY"}),
        (
            {"llm_provider": "gemini", "decision_provider": "openrouter"},
            {"GEMINI_API_KEY", "OPENROUTER_API_KEY"},
        ),
    ],
)
def test_only_the_chosen_providers_keys_are_required(
    chosen: dict[str, Any], keys: set[str]
) -> None:
    assert required_llm_keys(Settings(**(MODELS | chosen))).keys() == keys


def test_a_provider_that_may_keep_what_it_is_sent_is_warned_about(
    caplog: pytest.LogCaptureFixture,
) -> None:
    Gateway(settings_for("openrouter"), None)
    assert not caplog.records
    Gateway(settings_for("gemini"), None)
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert "Gemini" in caplog.text


async def test_without_openrouter_the_decision_gates_ask_the_fast_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = Service('{"probability": 0.8}')
    monkeypatch.setattr(
        "app.llm.gateway.OpenAICompatibleModel", SimpleNamespace(from_settings=service.model)
    )
    async with httpx.AsyncClient() as http:
        gate = Gateway(settings_for("gemini"), None).decisions(Role.CLAIM_GATE, http)
        p = await gate.probability(
            task="gate-claim", state="Ravi: 30 lakh.", instructions="A claim?", true="t", false="f"
        )

    assert p == 0.8
    assert service.sent["model"] == "their-fast-model"
    assert service.sent["messages"][1]["content"] == "Ravi: 30 lakh."


class Scripted:
    def __init__(self, answer: dict[str, Any]) -> None:
        self._answer = answer

    async def answer[T: BaseModel](
        self, *, task: str, system: str, prompt: str, schema: type[T], max_output_tokens: int
    ) -> T:
        return schema.model_validate(self._answer)


async def test_a_prompted_choice_covers_every_criterion() -> None:
    options = [{"key": "a", "probability": 0.9}, {"key": "made up", "probability": 0.1}]
    decisions = PromptedDecisions(Scripted({"options": options}))

    chosen = await decisions.choice(
        task="t", state="s", instructions="i", criteria={"a": "A", "b": "B"}
    )

    assert chosen == {"a": 0.9, "b": 0.0}


async def test_a_prompted_probability_outside_0_to_1_is_an_error() -> None:
    with pytest.raises(ModelError, match="probability"):
        await PromptedDecisions(Scripted({"probability": 85})).probability(
            task="t", state="s", instructions="i", true="t", false="f"
        )
