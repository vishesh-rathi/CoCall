from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import SessionFactory
from app.transcript.model import Participant, Utterance
from app.transcript.repository import TranscriptRepository
from tests.api.conftest import MEET, RECALL_BASE, add_delegate, an_email, owner_joins, sign_in
from tests.fakes.recall import FakeBots
from tests.recall.packets import audio_packet


def test_a_delegate_sees_the_meeting_the_owner_shared(
    client: TestClient, bots_in_call: FakeBots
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
    client: TestClient, bots_in_call: FakeBots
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
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    ravi = an_email()
    add_delegate(client, meeting["id"], ravi)
    sign_in(client, ravi, name="Ravi")

    assert add_delegate(client, meeting["id"], an_email()).status_code == 403
    assert client.delete(f"/api/meetings/{meeting['id']}/delegates/{ravi}").status_code == 403
    assert client.delete(f"/api/meetings/{meeting['id']}").status_code == 403
    assert client.get(f"/api/meetings/{meeting['id']}").json()["delegates"] == [ravi]


@pytest.mark.parametrize("email", ["not an email", "a@b", f"{'x' * 320}@example.com"])
def test_a_delegate_email_must_look_like_one(
    client: TestClient, bots_in_call: FakeBots, email: str
) -> None:
    meeting = owner_joins(client)

    response = add_delegate(client, meeting["id"], email)

    assert response.status_code == 422
    assert response.json() == {
        "detail": "That doesn't look like an email address. Please check it and try again."
    }


def test_delegate_emails_are_matched_regardless_of_case_and_spacing(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    ravi = an_email()

    shared = add_delegate(client, meeting["id"], f"  {ravi.upper()} ").json()
    assert shared["delegates"] == [ravi]

    removed = client.delete(f"/api/meetings/{meeting['id']}/delegates/{ravi.upper()}")
    assert removed.json()["delegates"] == []


def test_removing_a_delegate_checks_the_email_too(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)

    response = client.delete(f"/api/meetings/{meeting['id']}/delegates/not-an-email")

    assert response.status_code == 422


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
    await TranscriptRepository(session_factory).store(
        Utterance(
            meeting_id=meeting_id,
            participant=Participant(key="100", name="Asha"),
            started_at=start,
            ended_at=start + timedelta(seconds=2),
            text="Namaste, let's begin.",
            language="hi-IN",
        )
    )


async def test_a_deleted_meeting_is_hidden_at_once_and_its_owner_can_restore_it(
    client: TestClient, bots_in_call: FakeBots, session_factory: SessionFactory
) -> None:
    meeting = owner_joins(client)
    await _store_utterance(session_factory, UUID(meeting["id"]))

    assert client.delete(f"/api/meetings/{meeting['id']}").status_code == 204

    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404
    assert client.get(f"/api/meetings/{meeting['id']}/transcript").status_code == 404
    assert client.get("/api/meetings").json() == []
    [trashed] = client.get("/api/meetings/trash").json()
    assert trashed["id"] == meeting["id"] and trashed["purge_at"]
    restored = client.post(f"/api/meetings/trash/{meeting['id']}/restore")
    assert restored.status_code == 200
    assert len(client.get(f"/api/meetings/{meeting['id']}/transcript").json()["utterances"]) == 1


def test_only_the_owner_restores_a_meeting(client: TestClient, bots_in_call: FakeBots) -> None:
    meeting = owner_joins(client)
    delegate = an_email()
    add_delegate(client, meeting["id"], delegate)
    client.delete(f"/api/meetings/{meeting['id']}")

    sign_in(client, delegate)

    assert client.get("/api/meetings/trash").json() == []
    assert client.post(f"/api/meetings/trash/{meeting['id']}/restore").status_code == 404


async def test_deleting_a_meeting_permanently_removes_every_row_belonging_to_it(
    client: TestClient, bots_in_call: FakeBots, session_factory: SessionFactory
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

    response = client.delete(f"/api/meetings/{meeting['id']}?permanently=true")

    assert response.status_code == 204, response.text
    assert await _rows_for(session_factory, meeting_id) == {
        "meetings": 0,
        "meeting_delegates": 0,
        "participants": 0,
        "utterances": 0,
    }
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404


def test_deleting_a_meeting_the_agent_is_in_makes_it_leave_first(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)

    with client.websocket_connect(bots_in_call.ingest_path()) as ws:
        ws.send_text(audio_packet())
        response = client.delete(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 204
    assert bots_in_call.left
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404


def test_deleting_a_meeting_the_agent_is_still_joining_asks_it_to_leave(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    bots_in_call.codes_for_new_bots = ["joining_call", "in_waiting_room"]

    response = client.delete(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 204
    assert bots_in_call.left


def test_a_joining_agent_that_cannot_be_reached_does_not_block_deletion(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    bots_in_call.codes_for_new_bots = ["joining_call"]
    bots_in_call.leave_status = 400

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
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    bots_in_call.leave_status = 503

    with client.websocket_connect(bots_in_call.ingest_path()) as ws:
        ws.send_text(audio_packet())
        response = client.delete(f"/api/meetings/{meeting['id']}")
        kept = client.get(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 502
    assert kept.json()["status"] == "in_call"


def test_if_recall_cannot_say_where_an_agent_in_the_call_is_the_meeting_is_kept(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    bots_in_call.report_status = 503

    with client.websocket_connect(bots_in_call.ingest_path()) as ws:
        ws.send_text(audio_packet())
        response = client.delete(f"/api/meetings/{meeting['id']}")
        kept = client.get(f"/api/meetings/{meeting['id']}")

    assert response.status_code == 502
    assert kept.status_code == 200


def test_only_the_owner_switches_web_checks(client: TestClient, bots_in_call: FakeBots) -> None:
    meeting = owner_joins(client)
    assert meeting["web_checks"] is True
    delegate = an_email()
    add_delegate(client, meeting["id"], delegate)

    switched = client.patch(f"/api/meetings/{meeting['id']}", json={"web_checks": False})
    sign_in(client, delegate)
    refused = client.patch(f"/api/meetings/{meeting['id']}", json={"web_checks": True})

    assert switched.json()["web_checks"] is False
    assert refused.status_code == 403
    assert client.get(f"/api/meetings/{meeting['id']}").json()["web_checks"] is False


def test_the_owner_names_the_client_on_joining_and_changes_or_clears_it_later(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client, client_name="  Bharat   Steel  ")
    path = f"/api/meetings/{meeting['id']}"
    delegate = an_email()
    add_delegate(client, meeting["id"], delegate)

    renamed = client.patch(path, json={"client_name": "Bharat Steel Ltd"})
    web_checks_only = client.patch(path, json={"web_checks": False})
    too_long = client.patch(path, json={"client_name": "x" * 201})
    sign_in(client, delegate)
    refused = client.patch(path, json={"client_name": "Someone else"})
    seen_by_delegate = client.get(path).json()["client_name"]

    assert meeting["client_name"] == "Bharat Steel"
    assert renamed.json()["client_name"] == "Bharat Steel Ltd"
    assert web_checks_only.json()["client_name"] == "Bharat Steel Ltd"
    assert too_long.status_code == 422
    assert "200 characters" in too_long.json()["detail"]
    assert refused.status_code == 403
    assert seen_by_delegate == "Bharat Steel Ltd"


def test_an_empty_client_name_names_no_client(client: TestClient, bots_in_call: FakeBots) -> None:
    meeting = owner_joins(client, client_name="   ")
    path = f"/api/meetings/{meeting['id']}"
    named = client.patch(path, json={"client_name": "Acme"})

    cleared = client.patch(path, json={"client_name": ""})

    assert meeting["client_name"] is None
    assert named.json()["client_name"] == "Acme"
    assert cleared.json()["client_name"] is None
