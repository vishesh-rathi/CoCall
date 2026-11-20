import json
import logging
import threading
import time
from collections.abc import AsyncIterable, Callable, Iterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from cocall.api import create_app, ingest_url
from cocall.config import Settings
from cocall.speech.model import AudioChunk
from cocall.transcript.model import MeetingId, Utterance, UtteranceSink
from tests.api.conftest import PANEL_BASE, PUBLIC_BASE, RECALL_BASE, make_settings, sign_in
from tests.recall.packets import audio_packet, speech_on_packet, transcript_packet

INGEST_PREFIX = PUBLIC_BASE.replace("https://", "wss://") + "/recall/realtime/"


class EchoSpeech:
    """Stands in for the Sarvam pipeline: each chunk's PCM, read as text, is one Utterance."""

    async def transcribe(
        self, meeting_id: MeetingId, chunks: AsyncIterable[AudioChunk], sink: UtteranceSink
    ) -> None:
        async for chunk in chunks:
            await sink.accept(_echo(meeting_id, chunk))


class SpeechFinishingAtHangUp:
    """Holds every Utterance until the audio ends, as Sarvam's last finals arrive after it."""

    def __init__(self) -> None:
        self.heard = threading.Event()

    async def transcribe(
        self, meeting_id: MeetingId, chunks: AsyncIterable[AudioChunk], sink: UtteranceSink
    ) -> None:
        pending: list[Utterance] = []
        async for chunk in chunks:
            pending.append(_echo(meeting_id, chunk))
            self.heard.set()
        for utterance in pending:
            await sink.accept(utterance)


def _echo(meeting_id: MeetingId, chunk: AudioChunk) -> Utterance:
    at = chunk.captured_at
    return Utterance(meeting_id, chunk.participant, at, at, chunk.pcm.decode(), "en-IN")


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings, speech=EchoSpeech()), base_url=PANEL_BASE) as client:
        yield client


def join_meeting(client: TestClient) -> tuple[UUID, str, dict[str, Any]]:
    """Join as a new Owner; return the meeting id, the path Recall streams to, and the bot sent."""
    sign_in(client, f"{uuid4().hex[:12]}@example.com")
    with respx.mock(base_url=RECALL_BASE) as recall:
        recall.post("/bot/").mock(
            return_value=httpx.Response(201, json={"id": str(uuid4()), "status_changes": []})
        )
        meeting = client.post("/api/meetings", json={"url": "https://meet.google.com/a-b-c"})
        bot: dict[str, Any] = json.loads(recall.calls.last.request.content)
    url: str = bot["recording_config"]["realtime_endpoints"][0]["url"]
    path = "/recall/realtime/" + url.removeprefix(INGEST_PREFIX)
    return UUID(meeting.json()["id"]), path, bot


def eventually[T](read: Callable[[], T], expected: T, timeout_s: float = 5.0) -> None:
    """Wait for `read` to return `expected`: ingest is processed while the test thread waits."""
    deadline = time.monotonic() + timeout_s
    while (actual := read()) != expected:
        assert time.monotonic() < deadline, actual
        time.sleep(0.02)


def spoken(client: TestClient, meeting_id: UUID) -> list[tuple[str, str]]:
    response = client.get(f"/api/meetings/{meeting_id}/transcript")
    assert response.status_code == 200, response.text
    return [(u["speaker"], u["text"]) for u in response.json()["utterances"]]


def test_audio_from_each_participant_is_transcribed_into_the_meetings_transcript(
    client: TestClient,
) -> None:
    meeting_id, ingest_path, bot = join_meeting(client)
    assert "audio_separate_raw" in bot["recording_config"]

    with client.websocket_connect(ingest_path) as ws:
        ws.send_text(audio_packet(participant_id=1, name="Asha", pcm=b"Namaste"))
        ws.send_text(audio_packet(participant_id=2, name="Ravi", pcm=b"Hello"))

        eventually(lambda: spoken(client, meeting_id), [("Asha", "Namaste"), ("Ravi", "Hello")])


def test_utterances_finalized_as_the_call_ends_are_kept(settings: Settings) -> None:
    speech = SpeechFinishingAtHangUp()
    with TestClient(create_app(settings, speech=speech), base_url=PANEL_BASE) as client:
        meeting_id, ingest_path, _ = join_meeting(client)
        with client.websocket_connect(ingest_path) as ws:
            ws.send_text(audio_packet(name="Asha", pcm=b"Last words"))
            assert speech.heard.wait(timeout=5)
            assert spoken(client, meeting_id) == []

        assert spoken(client, meeting_id) == [("Asha", "Last words")]


def test_the_meeting_is_in_call_while_audio_streams_and_ended_after(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)

    with client.websocket_connect(ingest_path) as ws:
        ws.send_text(audio_packet())
        during = client.get(f"/api/meetings/{meeting_id}").json()

    after = client.get(f"/api/meetings/{meeting_id}").json()
    assert during["status"] == "in_call"
    assert during["started_at"] is not None
    assert after["status"] == "ended"
    assert after["ended_at"] is not None


def test_a_connection_with_an_unknown_token_is_refused(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/recall/realtime/not-a-real-token") as ws,
    ):
        ws.send_text(audio_packet())


def test_a_connection_without_a_token_is_refused(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/recall/realtime") as ws:
        ws.send_text(audio_packet())


def test_a_malformed_packet_is_logged_and_the_stream_continues(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)

    with client.websocket_connect(ingest_path) as ws:
        ws.send_text("garbage")
        ws.send_text(audio_packet(name="Asha", pcm=b"Still here"))

        eventually(lambda: spoken(client, meeting_id), [("Asha", "Still here")])
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_with_recall_transcription_recall_transcribes_into_the_transcript(
    database_url: str,
) -> None:
    settings = make_settings(database_url, transcription_source="recall")
    with TestClient(create_app(settings, speech=EchoSpeech()), base_url=PANEL_BASE) as client:
        meeting_id, ingest_path, bot = join_meeting(client)
        with client.websocket_connect(ingest_path) as ws:
            ws.send_text(speech_on_packet(absolute="2026-11-20T10:00:05Z", relative=5.0))
            ws.send_text(transcript_packet(words=[("Haan", 5.0, 5.4), ("ji", 5.5, 5.8)]))

            eventually(lambda: spoken(client, meeting_id), [("Asha", "Haan ji")])
        assert "transcript" in bot["recording_config"]


@pytest.mark.parametrize(
    ("public_base_url", "expected"),
    [
        ("https://abc.ngrok.app", "wss://abc.ngrok.app/recall/realtime/tok123"),
        ("http://localhost:8000/", "ws://localhost:8000/recall/realtime/tok123"),
    ],
)
def test_ingest_url_is_the_meetings_public_websocket_address(
    public_base_url: str, expected: str
) -> None:
    assert ingest_url(Settings(public_base_url=public_base_url), "tok123") == expected
