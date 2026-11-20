from collections.abc import Iterator
from contextlib import AbstractContextManager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from cocall.api import create_app
from cocall.config import Settings
from tests.api.conftest import PANEL_BASE, sign_in
from tests.api.test_recall_ingest import EchoSpeech, eventually, join_meeting, spoken
from tests.recall.packets import audio_packet

POLICY_VIOLATION = 1008


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings, speech=EchoSpeech()), base_url=PANEL_BASE) as client:
        yield client


def open_live(
    client: TestClient, meeting_id: object
) -> AbstractContextManager[WebSocketTestSession]:
    """The Panel's live websocket, carrying the session cookie as a browser would."""
    # TestClient's websockets go to its own host, so the cookie jar wouldn't send the cookie.
    cookie = "; ".join(f"{name}={value}" for name, value in client.cookies.items())
    return client.websocket_connect(
        f"/api/meetings/{meeting_id}/transcript/live", headers={"cookie": cookie}
    )


def test_the_owner_sees_each_utterance_live_with_speaker_time_and_text(
    client: TestClient,
) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)

    with open_live(client, meeting_id) as panel:
        assert panel.receive_json() == {"type": "subscribed"}
        with client.websocket_connect(ingest_path) as recall:
            recall.send_text(audio_packet(name="Asha", pcm=b"Pricing pe baat karte hain"))
            message = panel.receive_json()

    assert message["type"] == "utterance"
    utterance = message["utterance"]
    assert utterance["speaker"] == "Asha"
    assert utterance["text"] == "Pricing pe baat karte hain"
    assert utterance["started_at"] == "2026-11-20T10:15:30.250000Z"
    assert isinstance(utterance["id"], int)


def test_a_live_utterance_has_the_id_the_stored_transcript_gives_it(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)
    with client.websocket_connect(ingest_path) as recall:
        recall.send_text(audio_packet(name="Asha", pcm=b"Before the Panel opened"))
        eventually(lambda: len(spoken(client, meeting_id)), 1)

        with open_live(client, meeting_id) as panel:
            assert panel.receive_json() == {"type": "subscribed"}
            recall.send_text(audio_packet(name="Ravi", pcm=b"After"))
            live = panel.receive_json()["utterance"]

    stored = client.get(f"/api/meetings/{meeting_id}/transcript").json()["utterances"]
    assert [u["text"] for u in stored] == ["Before the Panel opened", "After"]
    assert stored[1] == live


def test_a_delegate_sees_the_transcript_live_and_stored(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)
    delegate = f"{uuid4().hex[:12]}@example.com"
    added = client.post(f"/api/meetings/{meeting_id}/delegates", json={"email": delegate})
    assert added.status_code == 200, added.text
    sign_in(client, delegate, name="Ravi Delegate")

    with open_live(client, meeting_id) as panel:
        assert panel.receive_json() == {"type": "subscribed"}
        with client.websocket_connect(ingest_path) as recall:
            recall.send_text(audio_packet(name="Asha", pcm=b"For the Delegate too"))
            assert panel.receive_json()["utterance"]["text"] == "For the Delegate too"

    assert spoken(client, meeting_id) == [("Asha", "For the Delegate too")]


def test_the_live_transcript_refuses_someone_signed_out(client: TestClient) -> None:
    meeting_id, _, _ = join_meeting(client)
    client.post("/api/auth/sign-out")

    with pytest.raises(WebSocketDisconnect) as refused, open_live(client, meeting_id) as panel:
        panel.receive_json()

    assert refused.value.code == POLICY_VIOLATION


def test_the_live_transcript_refuses_anyone_but_the_owner_or_a_delegate(
    client: TestClient,
) -> None:
    meeting_id, _, _ = join_meeting(client)
    sign_in(client, f"{uuid4().hex[:12]}@example.com", name="Someone Else")

    with pytest.raises(WebSocketDisconnect) as refused, open_live(client, meeting_id) as panel:
        panel.receive_json()

    assert refused.value.code == POLICY_VIOLATION


def test_the_stored_transcript_is_hidden_from_anyone_but_the_owner_or_a_delegate(
    client: TestClient,
) -> None:
    meeting_id, _, _ = join_meeting(client)
    sign_in(client, f"{uuid4().hex[:12]}@example.com", name="Someone Else")

    assert client.get(f"/api/meetings/{meeting_id}/transcript").status_code == 404
    client.post("/api/auth/sign-out")
    assert client.get(f"/api/meetings/{meeting_id}/transcript").status_code == 401
