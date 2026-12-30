"""No identifier or credential leaves in a model request (ADR 0017)."""

import logging
import threading
import time
from collections.abc import Mapping
from typing import Any

import pytest
from pydantic import BaseModel

from app.llm import ModelError
from app.llm.guardrails import GuardedModel, GuardedStreaming
from app.llm.redaction import RedactingDecisions, RedactingModel, RedactingStreaming
from app.privacy import CREDENTIAL_WITHHELD, WITHHELD, Audience, Found, redaction
from tests.llm.scripted_model import Request, ScriptedModel, ScriptedStream

PHONE = "+91 98765 43210"
KEY = "AKIAIOSFODNN7EXAMPLE"
TRANSCRIPT = f"Priya: my number is {PHONE}.\nRavi: the AWS key is {KEY}."


class Quote(BaseModel):
    text: str
    page: int


class Answer(BaseModel):
    reply: str
    quotes: list[Quote]


async def test_a_request_leaves_with_placeholders_and_its_answer_comes_back_restored(
    placeholder_tag: str,
) -> None:
    tag = placeholder_tag

    def script(request: Request) -> dict[str, Any]:
        assert PHONE not in request.prompt
        assert KEY not in request.prompt
        return {
            "reply": f"Call Priya on <PHONE_1_{tag}>; the key was <CREDENTIAL_1_{tag}>.",
            "quotes": [{"text": f"my number is <PHONE_1_{tag}>", "page": 3}],
        }

    inner = ScriptedModel(script)

    answer = await GuardedModel(RedactingModel(inner, Audience.PANEL)).answer(
        task="a-task",
        system="Answer from the transcript.",
        prompt=TRANSCRIPT,
        schema=Answer,
        max_output_tokens=100,
    )

    [request] = inner.requests
    assert f"<PHONE_1_{tag}>" in request.prompt
    assert f"<CREDENTIAL_1_{tag}>" in request.prompt
    assert answer == Answer(
        reply=f"Call Priya on {PHONE}; the key was {CREDENTIAL_WITHHELD}.",
        quotes=[Quote(text=f"my number is {PHONE}", page=3)],
    )


async def test_the_system_prompt_is_redacted_too() -> None:
    inner = ScriptedModel(lambda _request: {"reply": "ok", "quotes": []})

    await RedactingModel(inner, Audience.PANEL).answer(
        task="a-task",
        system=f"The host can be reached on {PHONE}.",
        prompt="hi",
        schema=Answer,
        max_output_tokens=10,
    )

    [request] = inner.requests
    assert PHONE not in request.system


async def test_a_stream_leaves_with_placeholders_and_comes_back_restored(
    placeholder_tag: str,
) -> None:
    inner = ScriptedStream(
        "Sure. Her number is <PHO", f"NE_1_{placeholder_tag}>. Anything", " else?"
    )

    chunks = [
        chunk
        async for chunk in GuardedStreaming(RedactingStreaming(inner, Audience.PANEL)).stream(
            task="a-task", system="Answer aloud.", prompt=TRANSCRIPT, max_output_tokens=100
        )
    ]

    [request] = inner.requests
    assert PHONE not in request.prompt
    assert "".join(chunks) == f"Sure. Her number is {PHONE}. Anything else?"
    assert chunks[0] == "Sure. "


async def test_a_stream_closed_early_closes_the_models_stream() -> None:
    inner = ScriptedStream("One. ", "Two. ", "Three. ")
    stream = RedactingStreaming(inner, Audience.PANEL).stream(
        task="a-task", system="s", prompt="p", max_output_tokens=10
    )

    assert await anext(stream) == "One. "
    await stream.aclose()

    assert inner.closed_early


class RecordingDecisions:
    def __init__(self) -> None:
        self.states: list[str] = []

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        self.states.append(state)
        return 0.7

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        self.states.append(state)
        return dict.fromkeys(criteria, 0.5)


async def test_a_decision_leaves_with_placeholders(placeholder_tag: str) -> None:
    inner = RecordingDecisions()
    decisions = RedactingDecisions(inner)

    p = await decisions.probability(
        task="a-task", state=TRANSCRIPT, instructions="i", true="t", false="f"
    )
    choice = await decisions.choice(
        task="a-task", state=TRANSCRIPT, instructions="i", criteria={"a": "A"}
    )

    assert p == 0.7
    assert choice == {"a": 0.5}
    assert all(PHONE not in state and KEY not in state for state in inner.states)
    assert all(f"<PHONE_1_{placeholder_tag}>" in state for state in inner.states)


def _finds_nothing(_text: str) -> list[Found]:
    return []


async def test_what_the_egress_check_catches_is_logged_as_an_error_by_kind_only(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A miss by detection is a gap to close: it is logged loudly, never with the value."""
    monkeypatch.setattr("app.privacy.redaction.find", _finds_nothing)
    inner = ScriptedModel(lambda _request: {"reply": "ok", "quotes": []})
    card = "4111 1111 1111 1111"

    with caplog.at_level(logging.ERROR, logger="app.llm.redaction"):
        await RedactingModel(inner, Audience.PANEL).answer(
            task="a-task", system="s", prompt=f"card {card}", schema=Answer, max_output_tokens=10
        )

    [request] = inner.requests
    assert card not in request.prompt
    [record] = caplog.records
    assert "1 CARD" in record.getMessage()
    assert card not in record.getMessage()


async def test_a_request_whose_redaction_overruns_its_deadline_is_never_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def slow_find(_text: str) -> list[Found]:
        time.sleep(0.3)
        return []

    monkeypatch.setattr("app.privacy.redaction.find", slow_find)
    monkeypatch.setattr("app.llm.redaction.REDACTION_DEADLINE_S", 0.05)
    inner = ScriptedModel(lambda _request: {"reply": "ok", "quotes": []})

    with pytest.raises(ModelError, match="Redaction took too long"):
        await RedactingModel(inner, Audience.PANEL).answer(
            task="a-task", system="s", prompt=TRANSCRIPT, schema=Answer, max_output_tokens=10
        )

    assert not inner.requests


async def test_a_decision_redacts_its_instructions_and_criteria_too() -> None:
    inner = RecordingCriteria()

    await RedactingDecisions(inner).choice(
        task="a-task",
        state="s",
        instructions=f"Is {PHONE} hers?",
        criteria={"yes": f"{PHONE} is hers", "no": "it isn't"},
    )

    [(instructions, criteria)] = inner.asked
    assert PHONE not in instructions
    assert all(PHONE not in text for text in criteria.values())
    assert set(criteria) == {"yes", "no"}
    assert criteria["no"] == "it isn't"


class RecordingCriteria(RecordingDecisions):
    def __init__(self) -> None:
        super().__init__()
        self.asked: list[tuple[str, Mapping[str, str]]] = []

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        self.asked.append((instructions, criteria))
        return dict.fromkeys(criteria, 0.5)


EMAIL = "rahul.sharma@acme.co.in"
AADHAAR = "2345 6789 0124"


async def test_a_stream_restores_alike_wherever_it_is_split(placeholder_tag: str) -> None:
    """The guide's streaming boundary: a placeholder, and an identifier the input held, split
    at every position between two chunks."""
    reply = f"Call <PHONE_1_{placeholder_tag}> or mail {EMAIL} today."
    expected = f"Call {PHONE} or mail {EMAIL} today."

    for cut in range(1, len(reply)):
        inner = ScriptedStream(reply[:cut], reply[cut:])
        chunks = RedactingStreaming(inner, Audience.PANEL).stream(
            task="a-task",
            system="Answer aloud.",
            prompt=f"Priya: {PHONE}, {EMAIL}",
            max_output_tokens=100,
        )
        assert "".join([chunk async for chunk in chunks]) == expected, cut


async def test_a_detector_that_fails_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(text: str) -> list[Found]:
        raise RuntimeError(f"choked on {text}")

    monkeypatch.setattr("app.privacy.redaction.find", broken)
    inner = ScriptedModel(lambda _request: {"reply": "ok", "quotes": []})
    streaming = ScriptedStream("ok")

    with pytest.raises(ModelError):
        await RedactingModel(inner, Audience.PANEL).answer(
            task="a-task", system="s", prompt=TRANSCRIPT, schema=Answer, max_output_tokens=10
        )
    with pytest.raises(ModelError):
        async for _ in RedactingStreaming(streaming, Audience.MEETING).stream(
            task="a-task", system="s", prompt=TRANSCRIPT, max_output_tokens=10
        ):
            pass

    assert inner.requests == streaming.requests == []
    assert "RuntimeError" in caplog.text
    assert PHONE not in caplog.text


@pytest.mark.parametrize(
    ("audience", "aadhaar_reads"),
    [(Audience.PANEL, AADHAAR), (Audience.MEETING, WITHHELD)],
)
async def test_each_audience_reads_back_only_the_kinds_it_may(
    placeholder_tag: str, audience: Audience, aadhaar_reads: str
) -> None:
    tag = placeholder_tag
    inner = ScriptedModel(
        lambda _request: {
            "reply": f"Phone <PHONE_1_{tag}>, Aadhaar <AADHAAR_1_{tag}>.",
            "quotes": [],
        }
    )

    answer = await RedactingModel(inner, audience).answer(
        task="a-task",
        system="s",
        prompt=f"Ravi: phone {PHONE}, Aadhaar {AADHAAR}.",
        schema=Answer,
        max_output_tokens=50,
    )

    assert answer.reply == f"Phone {PHONE}, Aadhaar {aadhaar_reads}."


@pytest.mark.parametrize(
    "planted",
    [
        "<PHONE_1_zz>",  # another request's
        "<PHONE_9_{tag}>",  # one this request never made
        "&lt;PHONE_1_zz&gt;",
        "\\u003cPHONE_1_zz\\u003e",
        "{{PHONE_1_zz}}",
    ],
)
async def test_a_placeholder_this_request_never_made_is_withheld_however_written(
    placeholder_tag: str, planted: str
) -> None:
    written = planted.format(tag=placeholder_tag)
    inner = ScriptedModel(lambda _request: {"reply": f"Call {written}.", "quotes": []})

    answer = await RedactingModel(inner, Audience.PANEL).answer(
        task="a-task", system="s", prompt=TRANSCRIPT, schema=Answer, max_output_tokens=50
    )

    assert answer.reply == f"Call {WITHHELD}."


class Contact(BaseModel):
    kind: str
    value: str


class Person(BaseModel):
    name: str
    contacts: list[Contact]
    notes: dict[str, list[str]]


class People(BaseModel):
    people: list[Person]


async def test_a_structured_answer_is_restored_and_inspected_at_every_depth(
    placeholder_tag: str,
) -> None:
    tag = placeholder_tag
    inner = ScriptedModel(
        lambda _request: {
            "people": [
                {
                    "name": "Priya",
                    "contacts": [
                        {"kind": "phone", "value": f"<PHONE_1_{tag}>"},
                        {"kind": "email", "value": f"<EMAIL_1_{tag}>"},
                    ],
                    "notes": {"follow-up": [f"Ring <PHONE_1_{tag}> on Monday"]},
                },
                {
                    "name": "Ravi",
                    "contacts": [{"kind": "phone", "value": "+91 91234 56789"}],
                    "notes": {"made up": ["Card 4111 1111 1111 1111"]},
                },
            ]
        }
    )

    answer = await RedactingModel(inner, Audience.PANEL).answer(
        task="a-task",
        system="s",
        prompt=f"Priya: {PHONE}, {EMAIL}",
        schema=People,
        max_output_tokens=200,
    )

    priya, ravi = answer.people
    assert [c.value for c in priya.contacts] == [PHONE, EMAIL]
    assert priya.notes == {"follow-up": [f"Ring {PHONE} on Monday"]}
    assert ravi.contacts[0].value == WITHHELD
    assert ravi.notes == {"made up": [f"Card {WITHHELD}"]}


async def test_a_stream_never_reads_its_whole_prompt_on_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A long Transcript read there would hold up the live audio."""
    read_on: list[int] = []
    real = redaction.normalised

    def spy(text: str) -> Any:
        if "Priya" in text:
            read_on.append(threading.get_ident())
        return real(text)

    monkeypatch.setattr(redaction, "normalised", spy)
    model = RedactingStreaming(ScriptedStream("All ", "done. "), Audience.PANEL)

    said = [
        chunk
        async for chunk in model.stream(
            task="a-task", system="Answer.", prompt=TRANSCRIPT, max_output_tokens=100
        )
    ]

    assert "".join(said) == "All done. "
    assert read_on
    assert threading.get_ident() not in read_on
