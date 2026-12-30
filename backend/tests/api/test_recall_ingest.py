import json
import threading
from collections.abc import AsyncIterable, Iterator
from datetime import timedelta
from typing import Any

import pytest
import respx
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.ingest import ingest_url
from app.core.config import Settings
from app.speech import Keyterms, MeetingSpeechReport
from app.speech.model import AudioChunk
from app.transcript.model import MeetingId, Utterance, UtteranceSink
from tests.api.conftest import (
    FRONTEND_BASE,
    RECALL_BASE,
    build_app,
    eventually,
    join_meeting,
    make_settings,
    spoken,
)
from tests.fakes.speech import EchoSpeech, echoed
from tests.llm.scripted_model import Request, ScriptedModel
from tests.recall.packets import audio_packet, chat_packet, speech_on_packet, transcript_packet


class SpeechFinishingAtHangUp:
    """Holds every Utterance until the audio ends, as Sarvam's last finals arrive after it."""

    def __init__(self) -> None:
        self.heard = threading.Event()

    async def transcribe(
        self,
        meeting_id: MeetingId,
        chunks: AsyncIterable[AudioChunk],
        sink: UtteranceSink,
        *,
        keyterms: Keyterms,
    ) -> MeetingSpeechReport:
        pending: list[Utterance] = []
        async for chunk in chunks:
            pending.append(echoed(meeting_id, chunk))
            self.heard.set()
        for utterance in pending:
            await sink.accept(utterance)
        return MeetingSpeechReport(timedelta(), timedelta(), 0)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(
        build_app(settings, speech=EchoSpeech()),
        base_url=FRONTEND_BASE,
    ) as client:
        yield client


def test_audio_from_each_participant_is_transcribed_into_the_meetings_transcript(
    client: TestClient,
) -> None:
    meeting_id, ingest_path, bot = join_meeting(client)
    assert "audio_separate_raw" in bot["recording_config"]

    with client.websocket_connect(ingest_path) as ws:
        ws.send_text(audio_packet(participant_id=1, name="Asha", pcm=b"Namaste!"))
        ws.send_text(audio_packet(participant_id=2, name="Ravi", pcm=b"Hello!"))

        eventually(lambda: spoken(client, meeting_id), [("Asha", "Namaste!"), ("Ravi", "Hello!")])


def test_utterances_finalized_as_the_call_ends_are_kept(settings: Settings) -> None:
    speech = SpeechFinishingAtHangUp()
    with TestClient(build_app(settings, speech=speech), base_url=FRONTEND_BASE) as client:
        meeting_id, ingest_path, _ = join_meeting(client)
        with client.websocket_connect(ingest_path) as ws:
            ws.send_text(audio_packet(name="Asha", pcm=b"Last words"))
            assert speech.heard.wait(timeout=5)
            assert spoken(client, meeting_id) == []

        assert spoken(client, meeting_id) == [("Asha", "Last words")]


def test_audio_arriving_shows_the_meeting_is_in_call(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)

    with client.websocket_connect(ingest_path) as ws:
        ws.send_text(audio_packet())
        during = client.get(f"/api/meetings/{meeting_id}").json()

    assert during["status"] == "in_call"
    assert during["started_at"] is not None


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
    assert "Dropped an unrecognised message" in caplog.text
    assert "garbage" not in caplog.text  # Never the message itself.


def test_with_recall_transcription_recall_transcribes_into_the_transcript(
    database_url: str,
) -> None:
    settings = make_settings(database_url, transcription_source="recall")
    with TestClient(
        build_app(settings, speech=EchoSpeech()),
        base_url=FRONTEND_BASE,
    ) as client:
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


def test_an_invocation_in_chat_is_answered_in_chat_while_audio_flows(settings: Settings) -> None:
    def answer(_request: Request) -> dict[str, Any]:
        return {
            "answer": "Enterprise pricing is in the shared deck.",
            "found": True,
            "from_transcript": False,
            "passages": [],
        }

    model = ScriptedModel(answer)
    app = build_app(settings, speech=EchoSpeech(), model=model)
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id, ingest_path, bot = join_meeting(client)
        assert (
            "participant_events.chat_message"
            in (bot["recording_config"]["realtime_endpoints"][0]["events"])
        )
        with respx.mock(base_url=RECALL_BASE) as recall:
            sent = recall.post(path__regex=r"/bot/[^/]+/send_chat_message/$").respond(200, json={})
            with client.websocket_connect(ingest_path) as ws:
                ws.send_text(chat_packet("Can everyone hear me?"))
                ws.send_text(chat_packet("@CoCall where is enterprise pricing?"))
                ws.send_text(audio_packet(name="Asha", pcm=b"Namaste!"))
                eventually(lambda: sent.call_count, 1)
                eventually(lambda: spoken(client, meeting_id), [("Asha", "Namaste!")])

    assert json.loads(sent.calls.last.request.content) == {
        "to": "everyone",
        "message": "Enterprise pricing is in the shared deck.",
    }
    assert len(model.requests) == 1
