import base64
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from cocall.config import Settings
from cocall.recall import (
    BotStatus,
    RecallApiError,
    RecallClient,
    RecallError,
    RecallTranscription,
)

BASE = "https://ap-northeast-1.recall.ai/api/v1"
BOT_ID = "8f1f4c1e-0d6b-4a4e-9a57-1c2f0f0b9a10"
JPEG_MAGIC = b"\xff\xd8\xff"
RECALL_B64_LIMIT = 1_835_008
NOTICE = "CoCall is transcribing this meeting for Asha."


def bot_body(*codes: str) -> dict[str, Any]:
    return {
        "id": BOT_ID,
        "meeting_url": None,
        "recordings": [],
        "calendar_meetings": [],
        "status_changes": [
            {"code": code, "sub_code": None, "message": None, "created_at": "2026-11-20T10:00:00Z"}
            for code in codes
        ],
    }


@pytest.fixture
async def client() -> AsyncIterator[RecallClient]:
    settings = Settings(recall_api_key=SecretStr("test-key"), recall_region_base_url=BASE)
    async with RecallClient.from_settings(settings) as recall:
        yield recall


@respx.mock
async def test_create_bot_requests_separate_audio_streamed_to_ingest_without_retention(
    client: RecallClient,
) -> None:
    route = respx.post(f"{BASE}/bot/").respond(201, json=bot_body())

    bot_id = await client.create_bot(
        meeting_url="https://meet.google.com/abc-defg-hij",
        audio_ingest_url="wss://cocall.example/recall/audio",
        disclosure_notice=NOTICE,
    )

    assert bot_id == BOT_ID
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Token test-key"
    body = json.loads(request.content)
    assert {k: v for k, v in body.items() if k not in ("chat", "automatic_video_output")} == {
        "meeting_url": "https://meet.google.com/abc-defg-hij",
        "bot_name": "CoCall",
        "recording_config": {
            "audio_separate_raw": {},
            "retention": None,
            "realtime_endpoints": [
                {
                    "type": "websocket",
                    "url": "wss://cocall.example/recall/audio",
                    "events": ["audio_separate_raw.data"],
                }
            ],
        },
    }


@respx.mock
async def test_create_bot_posts_the_disclosure_notice_to_everyone_on_joining(
    client: RecallClient,
) -> None:
    route = respx.post(f"{BASE}/bot/").respond(201, json=bot_body())

    await client.create_bot(
        meeting_url="https://meet.google.com/abc-defg-hij",
        audio_ingest_url="wss://cocall.example/recall/audio",
        disclosure_notice=NOTICE,
    )

    body = json.loads(route.calls.last.request.content)
    assert body["chat"] == {"on_bot_join": {"send_to": "everyone", "message": NOTICE}}


@respx.mock
async def test_create_bot_shows_a_transcribing_image_on_camera_whether_recording_or_not(
    client: RecallClient,
) -> None:
    route = respx.post(f"{BASE}/bot/").respond(201, json=bot_body())

    await client.create_bot(
        meeting_url="https://meet.google.com/abc-defg-hij",
        audio_ingest_url="wss://cocall.example/recall/audio",
        disclosure_notice=NOTICE,
    )

    video = json.loads(route.calls.last.request.content)["automatic_video_output"]
    for state in ("in_call_recording", "in_call_not_recording"):
        assert video[state]["kind"] == "jpeg"
        image = base64.b64decode(video[state]["b64_data"], validate=True)
        assert image.startswith(JPEG_MAGIC)
        assert len(video[state]["b64_data"]) <= RECALL_B64_LIMIT


@respx.mock
async def test_create_bot_with_recall_transcription_streams_per_participant_transcripts(
    client: RecallClient,
) -> None:
    route = respx.post(f"{BASE}/bot/").respond(201, json=bot_body())

    await client.create_bot(
        meeting_url="https://meet.google.com/abc-defg-hij",
        audio_ingest_url="wss://cocall.example/recall/audio",
        disclosure_notice=NOTICE,
        transcription=RecallTranscription(provider="deepgram_streaming"),
    )

    body = json.loads(route.calls.last.request.content)
    assert body["chat"]["on_bot_join"]["message"] == NOTICE
    assert body["recording_config"] == {
        "transcript": {
            "provider": {"deepgram_streaming": {}},
            "diarization": {"use_separate_streams_when_available": True},
        },
        "retention": None,
        "realtime_endpoints": [
            {
                "type": "websocket",
                "url": "wss://cocall.example/recall/audio",
                "events": ["transcript.data", "participant_events.speech_on"],
            }
        ],
    }


def test_sarvam_is_the_default_transcription_source() -> None:
    assert RecallTranscription.from_settings(Settings()) is None


def test_recall_transcription_source_uses_the_configured_provider() -> None:
    settings = Settings(
        transcription_source="recall", recall_transcription_provider="soniox_streaming"
    )

    assert RecallTranscription.from_settings(settings) == RecallTranscription(
        provider="soniox_streaming"
    )


@respx.mock
async def test_bot_status_is_the_latest_status_change(client: RecallClient) -> None:
    respx.get(f"{BASE}/bot/{BOT_ID}/").respond(
        200, json=bot_body("joining_call", "in_call_recording")
    )

    status = await client.bot_status(BOT_ID)

    assert status == BotStatus(code="in_call_recording", sub_code=None)
    assert status.phase == "in call"


@respx.mock
async def test_bot_with_no_status_changes_yet_is_joining(client: RecallClient) -> None:
    respx.get(f"{BASE}/bot/{BOT_ID}/").respond(200, json=bot_body())

    status = await client.bot_status(BOT_ID)

    assert status.phase == "joining"


@pytest.mark.parametrize(
    ("code", "phase"),
    [
        ("joining_call", "joining"),
        ("in_waiting_room", "joining"),
        ("in_call_not_recording", "in call"),
        ("in_call_recording", "in call"),
        ("call_ended", "leaving"),
        ("fatal", "done"),
        ("done", "done"),
        ("some_future_code", "unknown"),
    ],
)
def test_status_codes_map_to_phases(code: str, phase: str) -> None:
    assert BotStatus(code=code, sub_code=None).phase == phase


@respx.mock
async def test_leave_asks_the_bot_to_leave_the_call(client: RecallClient) -> None:
    route = respx.post(f"{BASE}/bot/{BOT_ID}/leave_call/").respond(200, json=bot_body())

    await client.leave(BOT_ID)

    assert route.called


@respx.mock
async def test_send_chat_message_posts_to_everyone(client: RecallClient) -> None:
    route = respx.post(f"{BASE}/bot/{BOT_ID}/send_chat_message/").respond(200, json=bot_body())

    await client.send_chat_message(BOT_ID, "CoCall is transcribing this meeting for Asha")

    assert json.loads(route.calls.last.request.content) == {
        "to": "everyone",
        "message": "CoCall is transcribing this meeting for Asha",
    }


@respx.mock
async def test_error_responses_raise_with_status_and_body(client: RecallClient) -> None:
    respx.post(f"{BASE}/bot/").respond(507, text="no bots available")

    with pytest.raises(RecallApiError) as raised:
        await client.create_bot(
            meeting_url="https://meet.google.com/x",
            audio_ingest_url="wss://x",
            disclosure_notice=NOTICE,
        )

    assert raised.value.status_code == 507
    assert raised.value.body == "no bots available"


@respx.mock
async def test_an_unreachable_recall_raises_a_recall_error(client: RecallClient) -> None:
    respx.post(f"{BASE}/bot/").mock(side_effect=httpx.ConnectError("connection refused"))

    with pytest.raises(RecallError):
        await client.create_bot(
            meeting_url="https://meet.google.com/x",
            audio_ingest_url="wss://x",
            disclosure_notice=NOTICE,
        )


@respx.mock
async def test_region_base_url_comes_from_settings() -> None:
    other = "https://us-east-1.recall.ai/api/v1"
    route = respx.get(f"{other}/bot/{BOT_ID}/").respond(200, json=bot_body("done"))
    settings = Settings(recall_api_key=SecretStr("k"), recall_region_base_url=f"{other}/")

    async with RecallClient.from_settings(settings) as recall:
        await recall.bot_status(BOT_ID)

    assert route.called
