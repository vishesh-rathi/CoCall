"""The decision-model adapter against OpenRouter's decisions endpoint, faked with respx."""

import json

import httpx
import pytest
import respx

from app.llm import ModelError
from app.llm.openrouter_decisions import OpenRouterDecisions

URL = "https://openrouter.ai/api/alpha/decisions"


def decisions() -> OpenRouterDecisions:
    return OpenRouterDecisions(httpx.AsyncClient(), "or-key", "liquid/d1.3-ultra")


@respx.mock
async def test_a_yes_no_question_returns_the_probability() -> None:
    route = respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={"answers": {"q": {"type": "noul", "noul": 0.83}}, "usage": {"input_tokens": 9}},
        )
    )

    p = await decisions().probability(
        task="a-task", state="Ravi: 30 lakh.", instructions="Claim?", true="t", false="f"
    )

    assert p == 0.83
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer or-key"
    assert json.loads(request.content) == {
        "model": "liquid/d1.3-ultra",
        "state": "Ravi: 30 lakh.",
        "questions": {
            "q": {"type": "noul", "instructions": "Claim?", "criteria": {"true": "t", "false": "f"}}
        },
        # Only to providers that neither store nor train on it (ADR 0017).
        "provider": {"data_collection": "deny", "zdr": True},
    }


@respx.mock
async def test_a_choice_returns_every_criterions_probability() -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={"answers": {"q": {"type": "choice", "choice": "a", "probabilities": {"a": 0.9}}}},
        )
    )

    probabilities = await decisions().choice(
        task="a-task", state="s", instructions="i", criteria={"a": "A", "b": "B"}
    )

    assert probabilities == {"a": 0.9, "b": 0.0}


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"answers": {"q": {"type": "refusal"}}}),
        httpx.Response(500, json={"error": "down"}),
        httpx.Response(200, json={"unexpected": True}),
    ],
)
async def test_a_refusal_failure_or_odd_answer_is_a_model_error(response: httpx.Response) -> None:
    respx.post(URL).mock(return_value=response)

    with pytest.raises(ModelError):
        await decisions().probability(
            task="a-task", state="s", instructions="i", true="t", false="f"
        )


@respx.mock
async def test_an_answer_that_does_not_parse_is_reported_without_quoting_it() -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(200, json={"answers": "Ravi's number is 98765 43210"})
    )

    with pytest.raises(ModelError) as failed:
        await decisions().probability(
            task="a-task", state="s", instructions="i", true="t", false="f"
        )

    assert "98765" not in str(failed.value)
    assert failed.value.__suppress_context__
