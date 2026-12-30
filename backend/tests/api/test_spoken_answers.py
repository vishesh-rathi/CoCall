"""Spoken answers end to end through the app (ticket 34): Recall's audio in over the ingest
socket, the real speech pipeline against a fake Sarvam STT, the Wake Phrase, the answer streamed
by a scripted model, the real Bulbul pool against a fake Sarvam TTS, the voice page's socket, and
the Agent's Utterance in the Transcript.

Only the vendors are faked; every piece of ours runs as in a meeting.
"""

import asyncio
import base64
import json
import struct
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.testclient import WebSocketTestSession

from app.core.config import Settings
from app.sarvam.stt import SarvamPool
from app.sarvam.tts import TtsPool, TtsTiming, Voices
from app.speech import StreamTiming
from app.voice.answering import ANSWERED_IN_CHAT, AnswerTiming
from tests.api.conftest import (
    FRONTEND_BASE,
    INGEST_PREFIX,
    PUBLIC_BASE,
    RECALL_BASE,
    build_app,
    eventually,
    sign_in,
)
from tests.llm.scripted_model import ScriptedStream
from tests.sarvam.fake_tts import API_KEY as TTS_KEY
from tests.sarvam.fake_tts import FakeSarvamTts, running_fake_sarvam_tts
from tests.speech.audio import CHUNK_MS, silence, speech
from tests.speech.fake_sarvam import API_KEY as STT_KEY
from tests.speech.fake_sarvam import FakeSarvam, running_fake_sarvam

ANSWER = "Delivery is on the fifth. Payment is on receipt."
START = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
TTS_TIMING = TtsTiming(
    open_spacing_s=0.0,
    retry_backoff_s=0.01,
    max_open_attempts=3,
    open_timeout_s=2.0,
    keepalive_s=20.0,
    first_audio_timeout_s=2.0,
)


class InThread[T]:
    """An async server (`running_*` context) on its own event loop, for sync TestClient tests."""

    def __init__(self, running: Callable[[], AbstractAsyncContextManager[T]]) -> None:
        self._running = running
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.server: T | None = None
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        async with self._running() as server:
            self.server = server
            self._ready.set()
            await self._stop.wait()

    def __enter__(self) -> T:
        self._thread.start()
        assert self._ready.wait(5)
        assert self.server is not None
        return self.server

    def __exit__(self, *_exc: object) -> None:
        assert self._loop is not None and self._stop is not None
        self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(5)


def audio_at(pcm: bytes, at: datetime, participant_id: int = 100, name: str = "Asha") -> str:
    return json.dumps(
        {
            "event": "audio_separate_raw.data",
            "data": {
                "data": {
                    "buffer": base64.b64encode(pcm).decode(),
                    "timestamp": {
                        "absolute": at.isoformat().replace("+00:00", "Z"),
                        "relative": (at - START).total_seconds(),
                    },
                    "participant": {
                        "id": participant_id,
                        "name": name,
                        "is_host": False,
                        "platform": "desktop",
                        "extra_data": {},
                    },
                },
                "realtime_endpoint": {"id": str(uuid4()), "metadata": {}},
                "recording": {"id": str(uuid4()), "metadata": {}},
                "bot": {"id": str(uuid4()), "metadata": {}},
            },
        }
    )


def say(ingest: WebSocketTestSession, *clips: bytes) -> None:
    """Send the clips one after another as Recall's 20 ms audio packets, timed from START."""
    say_from(ingest, START, *clips)


def say_from(
    ingest: WebSocketTestSession,
    at: datetime,
    *clips: bytes,
    participant: tuple[int, str] = (100, "Asha"),
) -> datetime:
    """Send the clips as one participant's packets from `at`; returns when they end."""
    step = CHUNK_MS * 32
    for clip in clips:
        for offset in range(0, len(clip), step):
            ingest.send_text(audio_at(clip[offset : offset + step], at, *participant))
            at += timedelta(milliseconds=CHUNK_MS)
    return at


@pytest.fixture
def stt() -> Iterator[FakeSarvam]:
    with InThread(running_fake_sarvam) as fake:
        yield fake


@pytest.fixture
def tts() -> Iterator[FakeSarvamTts]:
    with InThread(running_fake_sarvam_tts) as fake:
        yield fake


def join_with_voice(client: TestClient) -> tuple[UUID, str, str]:
    sign_in(client, f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com")
    with respx.mock(base_url=RECALL_BASE, assert_all_called=False) as recall:
        recall.post("/bot/").mock(
            return_value=httpx.Response(201, json={"id": str(uuid4()), "status_changes": []})
        )
        recall.get(path__regex=r"/bot/[^/]+/$").respond(200, json={"id": "x", "status_changes": []})
        meeting = client.post("/api/meetings", json={"url": "https://meet.google.com/a-b-c"})
        bot: dict[str, Any] = json.loads(recall.calls.last.request.content)
    ingest: str = bot["recording_config"]["realtime_endpoints"][0]["url"]
    page: str = bot["output_media"]["camera"]["config"]["url"]
    return (
        UUID(meeting.json()["id"]),
        "/recall/realtime/" + ingest.removeprefix(INGEST_PREFIX),
        page.removeprefix(PUBLIC_BASE) + "/ws",
    )


class PlayingPage:
    """The voice page's side of its socket: plays at once and reports as the real page does."""

    def __init__(self, socket: WebSocketTestSession) -> None:
        self.socket = socket
        self.states: list[str] = []
        self.audio: dict[int, bytearray] = {}

    def play_until_idle_after_speaking(self) -> None:
        spoke = False
        while True:
            message = self.socket.receive()
            if message.get("bytes") is not None:
                data: bytes = message["bytes"]
                (segment,) = struct.unpack(">I", data[:4])
                if segment not in self.audio:
                    self.audio[segment] = bytearray()
                    self._report("playing", segment)
                self.audio[segment] += data[4:]
                self._report("drained", segment, len(self.audio[segment]) // 2)
                continue
            control = json.loads(message["text"])
            if control["type"] == "state":
                self.states.append(control["state"])
                spoke = spoke or control["state"] == "speaking"
                if spoke and control["state"] == "idle":
                    return

    def _report(self, kind: str, segment: int, samples: int | None = None) -> None:
        self.socket.send_text(json.dumps({"type": kind, "segment": segment, "samples": samples}))


@pytest.mark.parametrize(
    ("said", "question", "language", "instruction"),
    [
        ("Hey CoCall, when is delivery?", "when is delivery?", "en-IN", "Answer in English"),
        ("हे कोकॉल, डिलीवरी कब है?", "डिलीवरी कब है?", "hi-IN", "Answer in Hindi"),
        ("CoCall, delivery kab hai?", "delivery kab hai?", "hi-IN", "as Hinglish does"),
    ],
)
def test_a_question_asked_aloud_is_answered_aloud_and_kept_in_the_transcript(
    settings: Settings,
    stt: FakeSarvam,
    tts: FakeSarvamTts,
    said: str,
    question: str,
    language: str,
    instruction: str,
) -> None:
    asked = speech(1.6, seed=340)
    stt.script(asked, said, language=language)
    voice_model = ScriptedStream("Delivery is on the ", "fifth. Payment is ", "on receipt.")
    app = build_app(
        settings.model_copy(update={"sarvam_api_key": SecretStr(STT_KEY)}),
        recognition=SarvamPool(stt.url, STT_KEY, 20, StreamTiming()),
        voice_model=voice_model,
        tts=TtsPool(TTS_KEY, TTS_TIMING, Voices(), url=tts.url),
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id, ingest_path, page_path = join_with_voice(client)
        with client.websocket_connect(page_path) as page_socket:
            page = PlayingPage(page_socket)
            page_socket.send_text(json.dumps({"type": "ready"}))
            with client.websocket_connect(ingest_path) as ingest:
                say(ingest, silence(0.4), asked, silence(1.5))
                page.play_until_idle_after_speaking()
                # The asker's Utterance is told once the turn's 2 s pause has passed.
                say(ingest, silence(1.0))

            def transcript() -> list[tuple[str, str, bool]]:
                body = client.get(f"/api/meetings/{meeting_id}/transcript").json()
                return [(u["speaker"], u["text"], u["by_agent"]) for u in body["utterances"]]

            eventually(
                transcript,
                [
                    ("Asha", said, False),
                    ("CoCall", ANSWER, True),
                ],
            )

    # The AI disclaimer may follow the answer, if its clip was made in time; it is no text.
    spoken = [bytes(pcm).decode() for pcm in list(page.audio.values())[:2]]
    assert spoken == [
        "Delivery is on the fifth.",
        "Payment is on receipt.",
    ]
    assert page.states[:1] == ["idle"]
    assert "thinking" in page.states and "speaking" in page.states
    [request] = voice_model.requests
    assert f"\n{question}\n</question>" in request.prompt
    assert instruction in request.system
    answered_in = {
        c.messages[0]["data"]["language_code"]
        for c in tts.connections
        if any(m["type"] == "text" and m["data"]["text"] in spoken for m in c.messages)
    }
    assert answered_in == {language}
    sent = [m["data"]["text"] for c in tts.connections for m in c.messages if m["type"] == "text"]
    assert {"Delivery is on the fifth.", "Payment is on receipt."} <= set(sent)


def test_while_someone_else_keeps_talking_the_answer_goes_to_chat_not_over_them(
    settings: Settings, stt: FakeSarvam, tts: FakeSarvamTts
) -> None:
    asked = speech(1.6, seed=341)
    stt.script(asked, "Hey CoCall, when is delivery?", language="en-IN")
    voice_model = ScriptedStream("Delivery is on the fifth.")
    app = build_app(
        settings.model_copy(update={"sarvam_api_key": SecretStr(STT_KEY)}),
        recognition=SarvamPool(stt.url, STT_KEY, 20, StreamTiming()),
        answer_timing=AnswerTiming(floor_wait_s=0.6),
        voice_model=voice_model,
        tts=TtsPool(TTS_KEY, TTS_TIMING, Voices(), url=tts.url),
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id, ingest_path, page_path = join_with_voice(client)
        with (
            respx.mock(base_url=RECALL_BASE, assert_all_called=False) as recall,
            client.websocket_connect(page_path) as page_socket,
            client.websocket_connect(ingest_path) as ingest,
        ):
            recall.get(path__regex=r"/bot/[^/]+/$").respond(
                200, json={"id": "x", "status_changes": []}
            )
            chat = recall.post(path__regex=r"/bot/[^/]+/send_chat_message/$").respond(200, json={})
            page_socket.send_text(json.dumps({"type": "ready"}))
            say(ingest, silence(0.4), asked)
            # Ravi starts as Asha stops and talks on, in real time, past the floor wait.
            at = START + timedelta(seconds=2.0)
            ravi = speech(2.5, seed=342)
            step = CHUNK_MS * 32
            for offset in range(0, len(ravi), step):
                ingest.send_text(audio_at(silence(CHUNK_MS / 1000), at))
                ingest.send_text(audio_at(ravi[offset : offset + step], at, 200, "Ravi"))
                at += timedelta(milliseconds=CHUNK_MS)
                time.sleep(CHUNK_MS / 1000)
            eventually(lambda: chat.call_count, 1)

        message = json.loads(chat.calls.last.request.content)["message"]
        assert message == f"To Asha: Delivery is on the fifth. {ANSWERED_IN_CHAT}"
        utterances = client.get(f"/api/meetings/{meeting_id}/transcript").json()["utterances"]
        assert not any(u["by_agent"] for u in utterances)


def test_someone_speaking_over_the_agent_stops_it_and_the_transcript_shows_it_cut_off(
    settings: Settings, stt: FakeSarvam, tts: FakeSarvamTts
) -> None:
    asked, ravi = speech(1.6, seed=343), speech(1.2, seed=344)
    stt.script(asked, "Hey CoCall, when is delivery?", language="en-IN")
    stt.script(ravi, "No, we moved it to the tenth.", language="en-IN")
    voice_model = ScriptedStream("Delivery is on the fifth of January. ", "Payment is on receipt.")
    app = build_app(
        settings.model_copy(update={"sarvam_api_key": SecretStr(STT_KEY)}),
        recognition=SarvamPool(stt.url, STT_KEY, 20, StreamTiming()),
        voice_model=voice_model,
        tts=TtsPool(TTS_KEY, TTS_TIMING, Voices(), url=tts.url),
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id, ingest_path, page_path = join_with_voice(client)
        with (
            client.websocket_connect(page_path) as page,
            client.websocket_connect(ingest_path) as ingest,
        ):
            page.send_text(json.dumps({"type": "ready"}))
            say(ingest, silence(0.4), asked, silence(1.5))
            # The page starts the answer and is still on its first sentence...
            first = None
            sent = bytearray()
            while first is None:
                message = page.receive()
                if message.get("bytes") is not None:
                    (first,) = struct.unpack(">I", message["bytes"][:4])
                    sent += message["bytes"][4:]
            page.send_text(json.dumps({"type": "playing", "segment": first}))
            # ...when Ravi speaks over it, on the packet clock after Asha's question.
            at = START + timedelta(seconds=3.5)
            step = CHUNK_MS * 32
            for offset in range(0, len(ravi), step):
                ingest.send_text(audio_at(ravi[offset : offset + step], at, 200, "Ravi"))
                at += timedelta(milliseconds=CHUNK_MS)
            controls: list[str] = []
            while "stop" not in controls:
                message = page.receive()
                if message.get("bytes") is not None:
                    if struct.unpack(">I", message["bytes"][:4])[0] == first:
                        sent += message["bytes"][4:]
                elif message.get("text") is not None:
                    kind = json.loads(message["text"])["type"]
                    if kind != "state":
                        controls.append(kind)
            # The fake Bulbul's audio is the sentence's own bytes: a third of it was heard.
            samples = len(sent) // 2 // 3
            page.send_text(json.dumps({"type": "stopped", "segment": first, "samples": samples}))
            say_from(ingest, at, silence(2.5), participant=(200, "Ravi"))

            def transcript() -> list[tuple[str, str, bool]]:
                body = client.get(f"/api/meetings/{meeting_id}/transcript").json()
                return [(u["speaker"], u["text"], u["by_agent"]) for u in body["utterances"]]

            eventually(lambda: len(transcript()), 3)
            stored = transcript()

    assert controls == ["duck", "pause", "stop"]
    [agent] = [u for u in stored if u[2]]
    assert agent[1].endswith("—")
    assert agent[1].startswith("Delivery")
    assert "Payment" not in agent[1]
    assert agent[1] == "Delivery is—"  # a third of the sentence's 7 words, to the word
    assert ("Ravi", "No, we moved it to the tenth.", False) in stored
