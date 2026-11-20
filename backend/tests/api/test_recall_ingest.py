import json
import logging
from collections.abc import Iterator
from uuid import UUID, uuid4

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from cocall.api import audio_ingest_url, create_app
from cocall.config import Settings
from cocall.speech.model import AudioChunk
from cocall.transcript.model import MeetingId
from tests.api.conftest import PANEL_BASE, PUBLIC_BASE, RECALL_BASE, sign_in
from tests.recall.packets import audio_packet

INGEST_PREFIX = PUBLIC_BASE.replace("https://", "wss://") + "/recall/audio/"

type Received = list[tuple[MeetingId, AudioChunk]]


@pytest.fixture
def received() -> Received:
    return []


@pytest.fixture
def client(settings: Settings, received: Received) -> Iterator[TestClient]:
    async def collect(meeting_id: MeetingId, chunk: AudioChunk) -> None:
        received.append((meeting_id, chunk))

    with TestClient(create_app(settings, on_audio=collect), base_url=PANEL_BASE) as client:
        yield client


def join_meeting(client: TestClient) -> tuple[UUID, str]:
    """Join through the Panel API and return the meeting id and the path Recall would stream to."""
    sign_in(client, f"{uuid4().hex[:12]}@example.com")
    with respx.mock(base_url=RECALL_BASE) as recall:
        recall.post("/bot/").mock(
            return_value=httpx.Response(201, json={"id": str(uuid4()), "status_changes": []})
        )
        meeting = client.post("/api/meetings", json={"url": "https://meet.google.com/a-b-c"})
        bot = json.loads(recall.calls.last.request.content)
    ingest_url: str = bot["recording_config"]["realtime_endpoints"][0]["url"]
    return UUID(meeting.json()["id"]), "/recall/audio/" + ingest_url.removeprefix(INGEST_PREFIX)


def test_each_packet_reaches_the_audio_handler_with_its_meeting(
    client: TestClient, received: Received
) -> None:
    meeting_id, ingest_path = join_meeting(client)

    with client.websocket_connect(ingest_path) as ws:
        ws.send_text(audio_packet(participant_id=1, name="Asha", pcm=b"\x00\x01"))
        ws.send_text(audio_packet(participant_id=2, name="Ravi", pcm=b"\x00\x01\x02\x03"))

    assert [(m, c.participant.name, c.pcm) for m, c in received] == [
        (meeting_id, "Asha", b"\x00\x01"),
        (meeting_id, "Ravi", b"\x00\x01\x02\x03"),
    ]


def test_the_meeting_is_in_call_while_audio_streams_and_ended_after(client: TestClient) -> None:
    meeting_id, ingest_path = join_meeting(client)

    with client.websocket_connect(ingest_path) as ws:
        ws.send_text(audio_packet())
        during = client.get(f"/api/meetings/{meeting_id}").json()

    after = client.get(f"/api/meetings/{meeting_id}").json()
    assert during["status"] == "in_call"
    assert during["started_at"] is not None
    assert after["status"] == "ended"
    assert after["ended_at"] is not None


def test_a_connection_with_an_unknown_token_is_refused(
    client: TestClient, received: Received
) -> None:
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/recall/audio/not-a-real-token") as ws,
    ):
        ws.send_text(audio_packet())

    assert received == []


def test_a_connection_without_a_token_is_refused(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/recall/audio") as ws:
        ws.send_text(audio_packet())


def test_a_malformed_packet_is_logged_and_the_stream_continues(
    client: TestClient, received: Received, caplog: pytest.LogCaptureFixture
) -> None:
    _, ingest_path = join_meeting(client)

    with client.websocket_connect(ingest_path) as ws:
        ws.send_text("garbage")
        ws.send_text(audio_packet(name="Asha"))

    assert [c.participant.name for _, c in received] == ["Asha"]
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_by_default_each_chunk_is_logged_with_participant_time_and_size(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="cocall.api")

    with TestClient(create_app(settings), base_url=PANEL_BASE) as client:
        _, ingest_path = join_meeting(client)
        with client.websocket_connect(ingest_path) as ws:
            ws.send_text(audio_packet(name="Asha", pcm=b"\x00" * 640))

    assert any(
        "Asha" in r.getMessage()
        and "2026-11-20T10:15:30.250000+00:00" in r.getMessage()
        and "640 bytes" in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.parametrize(
    ("public_base_url", "expected"),
    [
        ("https://abc.ngrok.app", "wss://abc.ngrok.app/recall/audio/tok123"),
        ("http://localhost:8000/", "ws://localhost:8000/recall/audio/tok123"),
    ],
)
def test_audio_ingest_url_is_the_meetings_public_websocket_address(
    public_base_url: str, expected: str
) -> None:
    assert audio_ingest_url(Settings(public_base_url=public_base_url), "tok123") == expected
