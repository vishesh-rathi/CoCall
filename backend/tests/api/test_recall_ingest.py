import logging

import pytest
from fastapi.testclient import TestClient

from cocall.api import audio_ingest_url, create_app
from cocall.config import Settings
from cocall.speech.model import AudioChunk
from tests.recall.packets import audio_packet


def test_ingest_websocket_hands_each_packet_on_as_an_audio_chunk() -> None:
    received: list[AudioChunk] = []

    async def collect(chunk: AudioChunk) -> None:
        received.append(chunk)

    with (
        TestClient(create_app(on_audio=collect)) as client,
        client.websocket_connect("/recall/audio") as ws,
    ):
        ws.send_text(audio_packet(participant_id=1, name="Asha", pcm=b"\x00\x01"))
        ws.send_text(audio_packet(participant_id=2, name="Ravi", pcm=b"\x00\x01\x02\x03"))

    assert [(c.participant.name, c.pcm) for c in received] == [
        ("Asha", b"\x00\x01"),
        ("Ravi", b"\x00\x01\x02\x03"),
    ]


def test_by_default_each_chunk_is_logged_with_participant_time_and_size(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="cocall.api")

    with TestClient(create_app()) as client, client.websocket_connect("/recall/audio") as ws:
        ws.send_text(audio_packet(name="Asha", pcm=b"\x00" * 640))

    assert any(
        "Asha" in r.getMessage()
        and "2026-11-20T10:15:30.250000+00:00" in r.getMessage()
        and "640 bytes" in r.getMessage()
        for r in caplog.records
    )


def test_a_malformed_packet_is_logged_and_the_stream_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    received: list[AudioChunk] = []

    async def collect(chunk: AudioChunk) -> None:
        received.append(chunk)

    with (
        TestClient(create_app(on_audio=collect)) as client,
        client.websocket_connect("/recall/audio") as ws,
    ):
        ws.send_text("garbage")
        ws.send_text(audio_packet(name="Asha"))

    assert [c.participant.name for c in received] == ["Asha"]
    assert any(r.levelno == logging.ERROR for r in caplog.records)


@pytest.mark.parametrize(
    ("public_base_url", "expected"),
    [
        ("https://abc.ngrok.app", "wss://abc.ngrok.app/recall/audio"),
        ("http://localhost:8000/", "ws://localhost:8000/recall/audio"),
    ],
)
def test_audio_ingest_url_is_the_public_websocket_address(
    public_base_url: str, expected: str
) -> None:
    assert audio_ingest_url(Settings(public_base_url=public_base_url)) == expected
