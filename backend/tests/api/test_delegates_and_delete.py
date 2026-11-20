import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import httpx2
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import text

from cocall.db import SessionFactory
from cocall.transcript.model import Participant, Utterance
from cocall.transcript.repository import TranscriptRepository
from tests.api.conftest import RECALL_BASE, sign_in
from tests.recall.packets import audio_packet

MEET = "https://meet.google.com/abc-defg-hij"


def an_email() -> str:
    return f"{uuid4().hex[:12]}@example.com"


@pytest.fixture
def recall() -> Iterator[respx.MockRouter]:
    """Recall, with every bot in the call; routes[1] is leaving and routes[2] its status."""
    with respx.mock(base_url=RECALL_BASE, assert_all_called=False) as router:
        router.post("/bot/").mock(side_effect=a_new_bot)
        router.post(path__regex=r"/bot/[^/]+/leave_call/$").respond(200, json={})
        router.get(path__regex=r"/bot/[^/]+/$").mock(side_effect=bot_reporting("in_call_recording"))
        yield router


def a_new_bot(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(201, json={"id": str(uuid4()), "status_changes": []})


def bot_reporting(*codes: str) -> Callable[[httpx.Request], httpx.Response]:
    def report(_request: httpx.Request) -> httpx.Response:
        changes = [{"code": code, "sub_code": None} for code in codes]
        return httpx.Response(200, json={"id": str(uuid4()), "status_changes": changes})

    return report


def owner_joins(client: TestClient) -> dict[str, Any]:
    sign_in(client, an_email(), name="Asha")
    response = client.post("/api/meetings", json={"url": MEET})
    assert response.status_code == 201, response.text
    return response.json()


def add_delegate(client: TestClient, meeting_id: str, email: str) -> httpx2.Response:
    return client.post(f"/api/meetings/{meeting_id}/delegates", json={"email": email})


def test_a_delegate_sees_the_meeting_the_owner_shared(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    ravi = an_email()

    response = add_delegate(client, meeting["id"], ravi.upper())

    assert response.status_code == 200, response.text
    assert response.json()["delegates"] == [ravi]
    assert response.json()["role"] == "owner"
    sign_in(client, ravi, name="Ravi")
    [seen] = client.get("/api/meetings").json()
    assert seen["id"] == meeting["id"]
    assert seen["role"] == "delegate"
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 200


def test_a_removed_delegate_no_longer_sees_the_meeting(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    ravi = an_email()
    add_delegate(client, meeting["id"], ravi)

    response = client.delete(f"/api/meetings/{meeting['id']}/delegates/{ravi.upper()}")

    assert response.status_code == 200, response.text
    assert response.json()["delegates"] == []
    sign_in(client, ravi, name="Ravi")
    assert client.get("/api/meetings").json() == []
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404


def test_a_delegate_cannot_manage_delegates_or_delete_the_meeting(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    ravi = an_email()
    add_delegate(client, meeting["id"], ravi)
    sign_in(client, ravi, name="Ravi")

    assert add_delegate(client, meeting["id"], an_email()).status_code == 403
    assert client.delete(f"/api/meetings/{meeting['id']}/delegates/{ravi}").status_code == 403
    assert client.delete(f"/api/meetings/{meeting['id']}").status_code == 403
    assert client.get(f"/api/meetings/{meeting['id']}").json()["delegates"] == [ravi]


def test_a_stranger_cannot_tell_the_meeting_exists(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    sign_in(client, an_email(), name="Mallory")

    assert add_delegate(client, meeting["id"], an_email()).status_code == 404
    assert client.delete(f"/api/meetings/{meeting['id']}").status_code == 404


def test_a_delegate_email_must_look_like_one(client: TestClient, recall: respx.MockRouter) -> None:
    meeting = owner_joins(client)

    assert add_delegate(client, meeting["id"], "not an email").status_code == 422


async def _rows_for(session_factory: SessionFactory, meeting_id: UUID) -> dict[str, int]:
    tables = ("meetings", "meeting_delegates", "participants", "utterances")
    counts: dict[str, int] = {}
    async with session_factory() as session:
        for table in tables:
            key = "id" if table == "meetings" else "meeting_id"
            query = text(f"SELECT count(*) FROM {table} WHERE {key} = :id")
            counts[table] = (await session.execute(query, {"id": meeting_id})).scalar_one()
    return counts


async def _store_utterance(session_factory: SessionFactory, meeting_id: UUID) -> None:
    start = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    await TranscriptRepository(session_factory).accept(
        Utterance(
            meeting_id=meeting_id,
            participant=Participant(key="100", name="Asha"),
            started_at=start,
            ended_at=start + timedelta(seconds=2),
            text="Namaste, let's begin.",
            language="hi-IN",
        )
    )


async def test_deleting_a_meeting_removes_every_row_belonging_to_it(
    client: TestClient, recall: respx.MockRouter, session_factory: SessionFactory
) -> None:
    meeting = owner_joins(client)
    meeting_id = UUID(meeting["id"])
    add_delegate(client, meeting["id"], an_email())
    await _store_utterance(session_factory, meeting_id)
    assert await _rows_for(session_factory, meeting_id) == {
        "meetings": 1,
        "meeting_delegates": 1,
        "participants": 1,
        "utterances": 1,
    }

    response = client.delete(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 204, response.text
    assert await _rows_for(session_factory, meeting_id) == {
        "meetings": 0,
        "meeting_delegates": 0,
        "participants": 0,
        "utterances": 0,
    }
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404


def ingest_path(recall: respx.MockRouter) -> str:
    bot = json.loads(recall.routes[0].calls.last.request.content)
    url: str = bot["recording_config"]["realtime_endpoints"][0]["url"]
    return "/recall/realtime/" + url.rsplit("/", 1)[1]


def test_deleting_a_meeting_the_agent_is_in_makes_it_leave_first(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)

    with client.websocket_connect(ingest_path(recall)) as ws:
        ws.send_text(audio_packet())
        response = client.delete(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 204
    assert recall.routes[1].called
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404


def test_deleting_a_meeting_the_agent_is_still_joining_asks_it_to_leave(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    recall.routes[2].mock(side_effect=bot_reporting("joining_call", "in_waiting_room"))

    response = client.delete(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 204
    assert recall.routes[1].called


def test_a_joining_agent_that_cannot_be_reached_does_not_block_deletion(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    recall.routes[2].mock(side_effect=bot_reporting("joining_call"))
    recall.routes[1].respond(400, text="bot is not in a call")

    response = client.delete(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 204
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404


def test_deleting_a_meeting_the_agent_never_joined_leaves_recall_alone(
    client: TestClient,
) -> None:
    sign_in(client, an_email(), name="Asha")
    with respx.mock(base_url=RECALL_BASE) as recall:
        recall.post("/bot/").respond(507, text="no bots available")
        client.post("/api/meetings", json={"url": MEET})
        [meeting] = client.get("/api/meetings").json()

        response = client.delete(f"/api/meetings/{meeting['id']}")
        recall_requests = len(recall.calls)

    assert response.status_code == 204
    assert recall_requests == 1


def test_if_the_agent_cannot_be_made_to_leave_a_live_call_the_meeting_is_kept(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    recall.routes[1].respond(503, text="unavailable")

    with client.websocket_connect(ingest_path(recall)) as ws:
        ws.send_text(audio_packet())
        response = client.delete(f"/api/meetings/{meeting['id']}")
        kept = client.get(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 502
    assert kept.json()["status"] == "in_call"


def test_deleting_a_meeting_whose_agent_already_left_does_not_ask_it_to_leave(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    recall.routes[2].mock(side_effect=bot_reporting("joining_call", "in_call_recording", "done"))

    response = client.delete(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 204
    assert not recall.routes[1].called


def test_if_recall_cannot_say_where_an_agent_in_the_call_is_the_meeting_is_kept(
    client: TestClient, recall: respx.MockRouter
) -> None:
    meeting = owner_joins(client)
    recall.routes[2].respond(503, text="unavailable")

    with client.websocket_connect(ingest_path(recall)) as ws:
        ws.send_text(audio_packet())
        response = client.delete(f"/api/meetings/{meeting['id']}")
        kept = client.get(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 502
    assert kept.status_code == 200
