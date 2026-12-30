import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.core.db import SessionFactory
from tests.answers.web_lookup import FROM_RBI, LOOKS_UP
from tests.api.conftest import (
    FRONTEND_BASE,
    add_delegate,
    an_email,
    build_app,
    join,
    owner_joins,
    sign_in,
    wait_until_ready,
)
from tests.fakes.recall import FakeBots
from tests.fakes.web import RBI, FakeWeb
from tests.llm.scripted_model import Request, ScriptedModel, failing


def answers_from_passages(request: Request) -> dict[str, Any]:
    if "keyterms" in request.schema.model_fields:
        return {"keyterms": []}
    if "query" in request.schema.model_fields:
        return {"query": "Pro plan price"}
    found = "30 lakh" in request.prompt
    return {
        "answer": "Our floor is 30 lakh." if found else "Not in the Materials.",
        "found": found,
        "from_transcript": False,
        "passages": ["P1"] if found else [],
    }


def app_client(settings: Settings, model: ScriptedModel) -> TestClient:
    app = build_app(settings, model=model, fast_model=model)
    return TestClient(app, base_url=FRONTEND_BASE)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with app_client(settings, ScriptedModel(answers_from_passages)) as client:
        yield client


def test_an_ask_is_answered_from_internal_materials(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    client.post(
        f"/api/meetings/{meeting['id']}/materials",
        files={"file": ("margins.txt", b"Floor price: 30 lakh")},
    )
    wait_until_ready(client, meeting["id"])

    response = client.post(
        f"/api/meetings/{meeting['id']}/asks", json={"question": "  What's our floor? "}
    )

    assert response.status_code == 200, response.text
    turn = response.json()
    assert (turn["question"], turn["answer"], turn["found"]) == (
        "What's our floor?",
        "Our floor is 30 lakh.",
        True,
    )
    assert (turn["from_transcript"], turn["materials"]) == (False, ["margins.txt"])
    [citation] = turn["citations"]
    assert (citation["filename"], citation["location"], citation["passage"]) == (
        "margins.txt",
        "",
        "Floor price: 30 lakh",
    )
    assert turn["asked_at"]


def test_a_material_in_the_trash_leaves_the_conversations_citations_at_once(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    material = client.post(
        f"/api/meetings/{meeting['id']}/materials",
        files={"file": ("margins.txt", b"Floor price: 30 lakh")},
    ).json()
    wait_until_ready(client, meeting["id"])
    client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "What's our floor?"})

    client.delete(f"/api/meetings/{meeting['id']}/materials/{material['id']}")

    [turn] = client.get(f"/api/meetings/{meeting['id']}/asks").json()["asks"]
    assert (turn["citations"], turn["materials"]) == ([], [])


async def test_a_deleted_material_past_its_retention_stays_out_of_citations_until_purged(
    client: TestClient, bots_in_call: FakeBots, session_factory: SessionFactory
) -> None:
    """Past its 7 days it leaves the Trash list, but its row waits for the hourly purge: it is
    still deleted, so nothing cites it meanwhile."""
    meeting = owner_joins(client)
    material = client.post(
        f"/api/meetings/{meeting['id']}/materials",
        files={"file": ("margins.txt", b"Floor price: 30 lakh")},
    ).json()
    wait_until_ready(client, meeting["id"])
    client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "What's our floor?"})
    client.delete(f"/api/meetings/{meeting['id']}/materials/{material['id']}")
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE materials SET deleted_at = :at WHERE id = :id"),
            {"at": datetime.now(UTC) - timedelta(days=8), "id": UUID(material["id"])},
        )

    [turn] = client.get(f"/api/meetings/{meeting['id']}/asks").json()["asks"]
    assert (turn["citations"], turn["materials"]) == ([], [])


@pytest.mark.parametrize("permanently", [False, True])
def test_an_answer_drawn_from_a_deleted_material_never_reaches_the_model_again(
    settings: Settings, bots_in_call: FakeBots, permanently: bool
) -> None:
    """ADR 0014: a deleted Material stops shaping answers at once, follow-ups included."""
    model = ScriptedModel(answers_from_passages)
    with app_client(settings, model) as client:
        meeting = owner_joins(client)
        client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Enterprise price?"})
        material = client.post(
            f"/api/meetings/{meeting['id']}/materials",
            files={"file": ("margins.txt", b"Floor price: 30 lakh")},
        ).json()
        wait_until_ready(client, meeting["id"])
        client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "What's our floor?"})
        client.delete(
            f"/api/meetings/{meeting['id']}/materials/{material['id']}"
            f"?permanently={str(permanently).lower()}"
        )

        client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "And for Pro?"})
        shown = questions(client, meeting["id"])

    *_, follow_up = [r for r in model.requests if r.schema.__name__ == "_ModelAnswer"]
    assert "30 lakh" not in follow_up.prompt
    assert "What's our floor?" not in follow_up.prompt
    assert "Enterprise price?" in follow_up.prompt
    assert shown == ["Enterprise price?", "What's our floor?", "And for Pro?"]


def test_only_the_owner_and_delegates_can_ask(client: TestClient, bots_in_call: FakeBots) -> None:
    meeting = owner_joins(client)

    sign_in(client, an_email())
    response = client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Floor?"})

    assert response.status_code == 404


def test_an_empty_question_is_refused(client: TestClient, bots_in_call: FakeBots) -> None:
    meeting = owner_joins(client)

    response = client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "  "})

    assert response.status_code == 422


def test_a_model_failure_is_reported(settings: Settings, bots_in_call: FakeBots) -> None:
    with app_client(settings, ScriptedModel(failing)) as client:
        meeting = owner_joins(client)

        response = client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Floor?"})

        kept = client.get(f"/api/meetings/{meeting['id']}/asks").json()

    assert response.status_code == 502
    assert "couldn't answer" in response.json()["detail"]
    assert kept == {"asks": []}


def questions(client: TestClient, meeting_id: str) -> list[str]:
    response = client.get(f"/api/meetings/{meeting_id}/asks")
    assert response.status_code == 200, response.text
    return [turn["question"] for turn in response.json()["asks"]]


def test_the_conversation_is_kept_in_order(client: TestClient, bots_in_call: FakeBots) -> None:
    meeting = owner_joins(client)
    for question in ("First?", "Second?", "Third?"):
        client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": question})

    assert questions(client, meeting["id"]) == ["First?", "Second?", "Third?"]


def test_a_follow_up_is_asked_with_the_conversation_so_far(
    settings: Settings, bots_in_call: FakeBots
) -> None:
    model = ScriptedModel(answers_from_passages)
    with app_client(settings, model) as client:
        meeting = owner_joins(client)
        client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Enterprise price?"})

        client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "And for Pro?"})

    first, follow_up = [r for r in model.requests if r.schema.__name__ == "_ModelAnswer"]
    assert "conversation_so_far" not in first.prompt
    assert "Enterprise price?" in follow_up.prompt
    assert "Not in the Materials." in follow_up.prompt


def test_each_persons_conversation_is_their_own(client: TestClient, bots_in_call: FakeBots) -> None:
    meeting = owner_joins(client)
    ravi = an_email()
    add_delegate(client, meeting["id"], ravi)
    client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Owner's question?"})
    owner_cookies = dict(client.cookies)

    sign_in(client, ravi)
    client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Ravi's question?"})
    assert questions(client, meeting["id"]) == ["Ravi's question?"]

    client.cookies.update(owner_cookies)
    assert questions(client, meeting["id"]) == ["Owner's question?"]


def test_clearing_forgets_only_your_own_conversation(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    ravi = an_email()
    add_delegate(client, meeting["id"], ravi)
    client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Owner's question?"})
    owner_cookies = dict(client.cookies)
    sign_in(client, ravi)
    client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Ravi's question?"})

    response = client.delete(f"/api/meetings/{meeting['id']}/asks")

    assert response.status_code == 204
    assert questions(client, meeting["id"]) == []
    client.cookies.update(owner_cookies)
    assert questions(client, meeting["id"]) == ["Owner's question?"]


def test_only_the_owner_and_delegates_can_read_or_clear_a_conversation(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)

    sign_in(client, an_email())

    assert client.get(f"/api/meetings/{meeting['id']}/asks").status_code == 404
    assert client.delete(f"/api/meetings/{meeting['id']}/asks").status_code == 404


def test_asking_too_often_is_refused_with_when_to_ask_again(
    settings: Settings, bots_in_call: FakeBots
) -> None:
    limited = settings.model_copy(update={"asks_per_minute": 2})
    with app_client(limited, ScriptedModel(answers_from_passages)) as client:
        meeting = owner_joins(client)
        url = f"/api/meetings/{meeting['id']}/asks"
        answered = [client.post(url, json={"question": f"Q{n}?"}).status_code for n in range(2)]

        refused = client.post(url, json={"question": "One more?"})

    assert answered == [200, 200]
    assert refused.status_code == 429
    assert 1 <= int(refused.headers["retry-after"]) <= 60


def test_asking_across_meetings_counts_against_one_hourly_limit_per_person(
    settings: Settings, bots_in_call: FakeBots
) -> None:
    limited = settings.model_copy(update={"asks_per_minute": 10, "asks_per_hour": 3})
    with app_client(limited, ScriptedModel(answers_from_passages)) as client:
        first = owner_joins(client)
        second = join(client)
        urls = [f"/api/meetings/{m['id']}/asks" for m in (first, first, second)]
        answered = [client.post(url, json={"question": "Q?"}).status_code for url in urls]

        refused = client.post(f"/api/meetings/{second['id']}/asks", json={"question": "Q?"})

    assert answered == [200, 200, 200]
    assert refused.status_code == 429
    assert 60 < int(refused.headers["retry-after"]) <= 3_600


def test_an_ask_that_looks_something_up_keeps_the_pages_it_rests_on(
    settings: Settings, bots_in_call: FakeBots
) -> None:
    def script(request: Request) -> dict[str, Any]:
        if "keyterms" in request.schema.model_fields:
            return {"keyterms": []}
        base: dict[str, Any] = {"found": True, "from_transcript": False, "passages": []}
        return base | (FROM_RBI if "<web_results" in request.prompt else LOOKS_UP)

    app = build_app(settings, model=ScriptedModel(script), web=FakeWeb([RBI]))
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        asked = client.post(f"/api/meetings/{meeting['id']}/asks", json={"question": "Repo?"})
        kept = client.get(f"/api/meetings/{meeting['id']}/asks").json()["asks"]

    assert asked.status_code == 200, asked.text
    expected = [
        {
            "title": "Monetary policy statement",
            "url": "https://www.rbi.org.in/policy",
            "site": "rbi.org.in",
            "published": "05-Dec-2026",
        }
    ]
    assert asked.json()["web_sources"] == expected
    assert [turn["web_sources"] for turn in kept] == [expected]


def test_the_model_never_sees_an_identifier_from_a_material_yet_the_answer_carries_it(
    settings: Settings, bots_in_call: FakeBots
) -> None:
    """Every model the app is given sits behind redaction (ADR 0017)."""
    phone = "+91 98765 43210"

    def script(request: Request) -> dict[str, Any]:
        if "keyterms" in request.schema.model_fields:
            return {"keyterms": []}
        assert phone not in request.system + request.prompt
        found = re.search(r"<PHONE_1_[a-z0-9]{2}>", request.prompt)
        return {
            "answer": f"Their escalation line is {found[0]}." if found else "Not there.",
            "found": bool(found),
            "from_transcript": False,
            "passages": ["P1"] if found else [],
        }

    with app_client(settings, ScriptedModel(script)) as client:
        meeting = owner_joins(client)
        client.post(
            f"/api/meetings/{meeting['id']}/materials",
            files={"file": ("contacts.txt", f"Escalation line: {phone}".encode())},
        )
        wait_until_ready(client, meeting["id"])

        response = client.post(
            f"/api/meetings/{meeting['id']}/asks", json={"question": "Escalation number?"}
        )

    assert response.status_code == 200, response.text
    assert response.json()["answer"] == f"Their escalation line is {phone}."
