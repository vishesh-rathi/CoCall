import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
import respx
from pydantic import SecretStr

from cocall.config import Settings
from cocall.join import attend
from cocall.recall import BotStatus, RecallClient

BASE = "https://ap-northeast-1.recall.ai/api/v1"
BOT_ID = "8f1f4c1e-0d6b-4a4e-9a57-1c2f0f0b9a10"
MEET = "https://meet.google.com/abc-defg-hij"
INGEST = "wss://cocall.example/recall/audio"


def bot_body(*codes: str) -> dict[str, Any]:
    return {
        "id": BOT_ID,
        "status_changes": [
            {"code": code, "sub_code": None, "message": None, "created_at": "2026-11-20T10:00:00Z"}
            for code in codes
        ],
    }


@pytest.fixture
async def recall() -> AsyncIterator[RecallClient]:
    settings = Settings(recall_api_key=SecretStr("k"), recall_region_base_url=BASE)
    async with RecallClient.from_settings(settings) as client:
        yield client


@respx.mock
async def test_attend_sends_the_bot_and_reports_each_phase_until_done(
    recall: RecallClient,
) -> None:
    create = respx.post(f"{BASE}/bot/").respond(201, json=bot_body())
    respx.get(f"{BASE}/bot/{BOT_ID}/").mock(
        side_effect=[
            respx.MockResponse(200, json=bot_body("joining_call")),
            respx.MockResponse(200, json=bot_body("joining_call")),
            respx.MockResponse(200, json=bot_body("joining_call", "in_call_recording")),
            respx.MockResponse(
                200, json=bot_body("joining_call", "in_call_recording", "call_ended")
            ),
            respx.MockResponse(200, json=bot_body("in_call_recording", "call_ended", "done")),
        ]
    )
    leave = respx.post(f"{BASE}/bot/{BOT_ID}/leave_call/").respond(200, json=bot_body())
    reported: list[BotStatus] = []

    async def report(status: BotStatus) -> None:
        reported.append(status)

    await attend(recall, MEET, INGEST, on_status=report, poll_interval_s=0)

    assert json.loads(create.calls.last.request.content)["meeting_url"] == MEET
    assert [s.phase for s in reported] == ["joining", "in call", "leaving", "done"]
    assert not leave.called


@respx.mock
async def test_cancelling_attend_makes_the_bot_leave(recall: RecallClient) -> None:
    respx.post(f"{BASE}/bot/").respond(201, json=bot_body())
    respx.get(f"{BASE}/bot/{BOT_ID}/").respond(200, json=bot_body("in_call_recording"))
    leave = respx.post(f"{BASE}/bot/{BOT_ID}/leave_call/").respond(200, json=bot_body())
    in_call = asyncio.Event()

    async def report(status: BotStatus) -> None:
        if status.phase == "in call":
            in_call.set()

    task = asyncio.create_task(attend(recall, MEET, INGEST, on_status=report, poll_interval_s=0))
    await in_call.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert leave.called
