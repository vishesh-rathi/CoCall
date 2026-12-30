import base64
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.bridge import AgentNotSentError, BotPhase, BotStatus, BotTrouble
from app.core.config import Settings
from app.recall import (
    RecallApiError,
    RecallClient,
    RecallError,
    RecallTranscription,
)
from app.recall.client import phase_of

BASE = "https://ap-northeast-1.recall.ai/api/v1"
BOT_ID = "8f1f4c1e-0d6b-4a4e-9a57-1c2f0f0b9a10"
MEETING_ID = UUID("0b3cbb0e-3e36-4a6f-8e0c-4a1f0a3f8f11")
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
        meeting_id=MEETING_ID,
        meeting_url="https://meet.google.com/abc-defg-hij",
        ingest_url="wss://cocall.example/recall/realtime",
        disclosure_notice=NOTICE,
    )

    assert bot_id == BOT_ID
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Token test-key"
    body = json.loads(request.content)
    assert {k: v for k, v in body.items() if k not in ("chat", "automatic_video_output")} == {
        "meeting_url": "https://meet.google.com/abc-defg-hij",
        "bot_name": "CoCall",
        "metadata": {"meeting_id": str(MEETING_ID)},
        "recording_config": {
            "audio_separate_raw": {},
            "retention": None,
            "realtime_endpoints": [
                {
                    "type": "websocket",
                    "url": "wss://cocall.example/recall/realtime",
                    "events": ["audio_separate_raw.data", "participant_events.chat_message"],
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
        meeting_id=MEETING_ID,
        meeting_url="https://meet.google.com/abc-defg-hij",
        ingest_url="wss://cocall.example/recall/realtime",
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
        meeting_id=MEETING_ID,
        meeting_url="https://meet.google.com/abc-defg-hij",
        ingest_url="wss://cocall.example/recall/realtime",
        disclosure_notice=NOTICE,
    )

    video = json.loads(route.calls.last.request.content)["automatic_video_output"]
    for state in ("in_call_recording", "in_call_not_recording"):
        assert video[state]["kind"] == "jpeg"
        image = base64.b64decode(video[state]["b64_data"], validate=True)
        assert image.startswith(JPEG_MAGIC)
        assert len(video[state]["b64_data"]) <= RECALL_B64_LIMIT


@respx.mock
async def test_create_bot_with_recall_transcription_streams_per_participant_transcripts() -> None:
    route = respx.post(f"{BASE}/bot/").respond(201, json=bot_body())
    settings = Settings(recall_api_key=SecretStr("test-key"), recall_region_base_url=BASE)
    transcription = RecallTranscription(provider="deepgram_streaming")

    async with RecallClient.from_settings(settings, transcription) as client:
        await client.create_bot(
            meeting_id=MEETING_ID,
            meeting_url="https://meet.google.com/abc-defg-hij",
            ingest_url="wss://cocall.example/recall/realtime",
            disclosure_notice=NOTICE,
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
                "url": "wss://cocall.example/recall/realtime",
                "events": [
                    "transcript.data",
                    "participant_events.speech_on",
                    "participant_events.chat_message",
                ],
            }
        ],
    }


@respx.mock
async def test_bot_phase_follows_the_latest_status_change(client: RecallClient) -> None:
    respx.get(f"{BASE}/bot/{BOT_ID}/").respond(
        200, json=bot_body("joining_call", "in_call_recording")
    )

    assert (await client.bot_phase(BOT_ID)).phase is BotPhase.IN_CALL


@respx.mock
async def test_bot_with_no_status_changes_yet_is_joining(client: RecallClient) -> None:
    respx.get(f"{BASE}/bot/{BOT_ID}/").respond(200, json=bot_body())

    assert await client.bot_phase(BOT_ID) == BotStatus(BotPhase.JOINING)


@respx.mock
async def test_a_phase_runs_from_its_first_status_change_not_the_later_ones(
    client: RecallClient,
) -> None:
    changes = [
        ("in_call_recording", "2026-12-01T13:33:20Z"),
        ("call_ended", "2026-12-01T14:56:11Z"),
        ("recording_done", "2026-12-01T14:56:11.5Z"),
        ("done", "2026-12-01T14:56:12Z"),
        ("media_expired", "2026-12-01T15:15:16Z"),
    ]
    body = bot_body() | {
        "status_changes": [{"code": code, "created_at": at} for code, at in changes]
    }
    respx.get(f"{BASE}/bot/{BOT_ID}/").respond(200, json=body)

    assert await client.bot_phase(BOT_ID) == BotStatus(
        BotPhase.LEFT, datetime(2026, 12, 1, 14, 56, 11, tzinfo=UTC)
    )


@pytest.mark.parametrize(
    ("code", "phase"),
    [
        ("joining_call", BotPhase.JOINING),
        ("in_waiting_room", BotPhase.JOINING),
        ("in_call_not_recording", BotPhase.IN_CALL),
        ("in_call_recording", BotPhase.IN_CALL),
        ("call_ended", BotPhase.LEFT),
        ("done", BotPhase.LEFT),
        ("fatal", BotPhase.FAILED),
        ("some_future_code", BotPhase.UNKNOWN),
    ],
)
def test_status_codes_map_to_phases(code: str, phase: BotPhase) -> None:
    assert phase_of(code) is phase


@respx.mock
async def test_leave_asks_the_bot_to_leave_the_call(client: RecallClient) -> None:
    route = respx.post(f"{BASE}/bot/{BOT_ID}/leave_call/").respond(200, json=bot_body())

    await client.leave(BOT_ID)

    assert route.called


@respx.mock
async def test_send_chat_posts_the_message_to_everyone(client: RecallClient) -> None:
    route = respx.post(f"{BASE}/bot/{BOT_ID}/send_chat_message/").respond(200, json={})

    await client.send_chat(BOT_ID, "Enterprise is 40 lakh.")

    assert json.loads(route.calls.last.request.content) == {
        "to": "everyone",
        "message": "Enterprise is 40 lakh.",
    }


@respx.mock
async def test_error_responses_raise_with_status_and_body(client: RecallClient) -> None:
    respx.post(f"{BASE}/bot/").respond(507, text="no bots available")

    with pytest.raises(RecallApiError) as raised:
        await client.create_bot(
            meeting_id=MEETING_ID,
            meeting_url="https://meet.google.com/x",
            ingest_url="wss://x",
            disclosure_notice=NOTICE,
        )

    assert raised.value.status_code == 507
    assert "no bots available" in str(raised.value)


@respx.mock
async def test_an_unreachable_recall_raises_a_recall_error(client: RecallClient) -> None:
    respx.post(f"{BASE}/bot/").mock(side_effect=httpx.ConnectError("connection refused"))

    with pytest.raises(RecallError):
        await client.create_bot(
            meeting_id=MEETING_ID,
            meeting_url="https://meet.google.com/x",
            ingest_url="wss://x",
            disclosure_notice=NOTICE,
        )


@respx.mock
async def test_region_base_url_comes_from_settings() -> None:
    other = "https://us-east-1.recall.ai/api/v1"
    route = respx.get(f"{other}/bot/{BOT_ID}/").respond(200, json=bot_body("done"))
    settings = Settings(recall_api_key=SecretStr("k"), recall_region_base_url=f"{other}/")

    async with RecallClient.from_settings(settings) as recall:
        await recall.bot_phase(BOT_ID)

    assert route.called


PAGE_URL = "https://cocall.example/voice/page-token"


@respx.mock
async def test_with_voice_the_bot_shows_and_speaks_through_our_page_on_a_bigger_bot(
    client: RecallClient,
) -> None:
    route = respx.post(f"{BASE}/bot/").respond(201, json=bot_body())

    await client.create_bot(
        meeting_id=MEETING_ID,
        meeting_url="https://meet.google.com/abc-defg-hij",
        ingest_url="wss://cocall.example/recall/realtime",
        disclosure_notice=NOTICE,
        voice_page_url=PAGE_URL,
    )

    body = json.loads(route.calls.last.request.content)
    assert body["output_media"] == {"camera": {"kind": "webpage", "config": {"url": PAGE_URL}}}
    # Recall refuses automatic video beside an Output Media camera; the page draws the tile.
    assert "automatic_video_output" not in body
    assert body["variant"] == {
        "zoom": "web_4_core",
        "google_meet": "web_4_core",
        "microsoft_teams": "web_4_core",
    }
    assert body["recording_config"]["retention"] is None


@respx.mock
async def test_without_voice_the_bot_has_no_page_and_the_default_size(
    client: RecallClient,
) -> None:
    route = respx.post(f"{BASE}/bot/").respond(201, json=bot_body())

    await client.create_bot(
        meeting_id=MEETING_ID,
        meeting_url="https://meet.google.com/abc-defg-hij",
        ingest_url="wss://cocall.example/recall/realtime",
        disclosure_notice=NOTICE,
        voice_page_url=None,
    )

    body = json.loads(route.calls.last.request.content)
    assert "output_media" not in body
    assert "variant" not in body
    assert "automatic_video_output" in body


@respx.mock
@pytest.mark.parametrize(
    ("status", "sent_none", "bad_link"),
    [(400, True, True), (402, True, False), (507, True, False), (502, False, False)],
)
async def test_a_refusal_says_whether_no_bot_was_sent_and_whether_the_link_was_bad(
    client: RecallClient, status: int, sent_none: bool, bad_link: bool
) -> None:
    respx.post(f"{BASE}/bot/").respond(status, text="no")

    with pytest.raises(RecallApiError) as raised:
        await client.create_bot(
            meeting_id=MEETING_ID,
            meeting_url="https://meet.google.com/abc-defg-hij",
            ingest_url="wss://x",
            disclosure_notice=NOTICE,
        )

    refused = raised.value
    assert isinstance(refused, AgentNotSentError) is sent_none
    assert (isinstance(refused, AgentNotSentError) and refused.bad_link) is bad_link


@respx.mock
async def test_the_bot_sent_for_a_meeting_is_found_by_its_metadata(client: RecallClient) -> None:
    route = respx.get(f"{BASE}/bot/", params={"metadata__meeting_id": str(MEETING_ID)})
    ours = bot_body("joining_call") | {"metadata": {"meeting_id": str(MEETING_ID)}}
    route.respond(200, json={"next": None, "results": [ours]})
    assert await client.bot_sent_for(MEETING_ID) == BOT_ID

    route.respond(200, json={"next": None, "results": []})
    assert await client.bot_sent_for(MEETING_ID) is None


@respx.mock
async def test_the_sub_code_of_the_phase_says_what_went_wrong(client: RecallClient) -> None:
    body = bot_body("in_waiting_room", "call_ended", "done")
    body["status_changes"][1]["sub_code"] = "bot_kicked_from_waiting_room"
    respx.get(f"{BASE}/bot/{BOT_ID}/").respond(200, json=body)

    assert (await client.bot_phase(BOT_ID)).trouble is BotTrouble.REFUSED


@respx.mock
@pytest.mark.parametrize("metadata", [{"meeting_id": str(uuid4())}, {}, None])
async def test_another_meetings_bot_is_never_taken_for_ours_should_recall_ignore_the_filter(
    client: RecallClient, metadata: dict[str, str] | None
) -> None:
    others = bot_body("in_call_recording") | {"id": str(uuid4()), "metadata": metadata}
    route = respx.get(f"{BASE}/bot/")
    route.respond(200, json={"next": None, "results": [others]})
    assert await client.bot_sent_for(MEETING_ID) is None

    ours = bot_body("joining_call") | {"metadata": {"meeting_id": str(MEETING_ID)}}
    route.respond(200, json={"next": None, "results": [others, ours]})
    assert await client.bot_sent_for(MEETING_ID) == BOT_ID


@respx.mock
async def test_an_answer_recall_shouldnt_give_is_a_bridge_error(client: RecallClient) -> None:
    respx.get(f"{BASE}/bot/{BOT_ID}/").respond(200, json={"unexpected": "shape"})
    respx.get(f"{BASE}/bot/").respond(200, text="<html>gateway</html>")

    with pytest.raises(RecallError):
        await client.bot_phase(BOT_ID)
    with pytest.raises(RecallError):
        await client.bot_sent_for(MEETING_ID)
