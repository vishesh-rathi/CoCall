"""A meeting's status follows its bot as the bridge reports it, while the meeting is active."""

import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from cocall.api import create_app
from cocall.config import Settings
from tests.api.conftest import PANEL_BASE, RECALL_BASE, make_settings, sign_in
from tests.api.test_recall_ingest import EchoSpeech, eventually
from tests.recall.packets import audio_packet

POLL_S = 0.02


class FakeBots:
    """Recall's bot endpoints: each bot reports the status codes it was given, joining at first."""

    def __init__(self) -> None:
        self.codes: dict[str, list[str]] = {}
        self.ingest_paths: dict[str, str] = {}
        self.left: list[str] = []

    def create(self, request: httpx.Request) -> httpx.Response:
        bot_id = str(uuid4())
        body = json.loads(request.content)
        url: str = body["recording_config"]["realtime_endpoints"][0]["url"]
        self.ingest_paths[bot_id] = "/recall/realtime/" + url.rsplit("/", 1)[1]
        return httpx.Response(201, json={"id": bot_id, "status_changes": []})

    def report(self, _request: httpx.Request, bot_id: str) -> httpx.Response:
        changes = [{"code": code, "sub_code": None} for code in self.codes.get(bot_id, [])]
        return httpx.Response(200, json={"id": bot_id, "status_changes": changes})

    def leave(self, _request: httpx.Request, bot_id: str) -> httpx.Response:
        self.left.append(bot_id)
        return httpx.Response(200, json={})


@pytest.fixture
def bots() -> Iterator[FakeBots]:
    fake = FakeBots()
    with respx.mock(base_url=RECALL_BASE, assert_all_called=False) as recall:
        recall.post("/bot/").mock(side_effect=fake.create)
        recall.get(path__regex=r"/bot/(?P<bot_id>[^/]+)/$").mock(side_effect=fake.report)
        recall.post(path__regex=r"/bot/(?P<bot_id>[^/]+)/leave_call/$").mock(side_effect=fake.leave)
        yield fake


@pytest.fixture
def settings(database_url: str) -> Settings:
    return make_settings(database_url, bot_status_poll_s=POLL_S)


def app_client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings, speech=EchoSpeech()), base_url=PANEL_BASE)


@pytest.fixture
def client(settings: Settings, bots: FakeBots) -> Iterator[TestClient]:
    with app_client(settings) as client:
        yield client


def join(client: TestClient, bots: FakeBots) -> tuple[str, str]:
    """Join as a new Owner; return the meeting id and the id of the bot sent."""
    sign_in(client, f"{uuid4().hex[:12]}@example.com")
    response = client.post("/api/meetings", json={"url": "https://meet.google.com/a-b-c"})
    assert response.status_code == 201, response.text
    return response.json()["id"], list(bots.ingest_paths)[-1]


def meeting(client: TestClient, meeting_id: str) -> dict[str, Any]:
    response = client.get(f"/api/meetings/{meeting_id}")
    assert response.status_code == 200, response.text
    return response.json()


def status(client: TestClient, meeting_id: str) -> str:
    return meeting(client, meeting_id)["status"]


def test_the_meeting_is_in_call_once_its_bot_is(client: TestClient, bots: FakeBots) -> None:
    meeting_id, bot_id = join(client, bots)
    bots.codes[bot_id] = ["joining_call", "in_waiting_room"]
    assert status(client, meeting_id) == "joining"

    bots.codes[bot_id] += ["in_call_recording"]

    eventually(lambda: status(client, meeting_id), "in_call")
    assert meeting(client, meeting_id)["started_at"] is not None


def test_the_meeting_ends_when_its_bot_leaves_the_call(client: TestClient, bots: FakeBots) -> None:
    meeting_id, bot_id = join(client, bots)
    bots.codes[bot_id] = ["joining_call", "in_call_recording"]
    eventually(lambda: status(client, meeting_id), "in_call")

    bots.codes[bot_id] += ["call_ended", "done"]

    eventually(lambda: status(client, meeting_id), "ended")
    assert meeting(client, meeting_id)["ended_at"] is not None


@pytest.mark.parametrize(
    "codes",
    [
        ["joining_call", "in_waiting_room", "call_ended"],
        ["joining_call", "fatal"],
        ["joining_call", "in_call_recording", "fatal"],
    ],
    ids=["refused-from-waiting-room", "fatal-while-joining", "fatal-in-call"],
)
def test_a_bot_that_never_got_in_or_broke_fails_the_meeting(
    client: TestClient, bots: FakeBots, codes: list[str]
) -> None:
    meeting_id, bot_id = join(client, bots)

    bots.codes[bot_id] = codes

    eventually(lambda: status(client, meeting_id), "failed")


def test_a_dropped_ingest_connection_does_not_end_the_meeting(
    client: TestClient, bots: FakeBots
) -> None:
    meeting_id, bot_id = join(client, bots)
    bots.codes[bot_id] = ["joining_call", "in_call_recording"]

    with client.websocket_connect(bots.ingest_paths[bot_id]) as ws:
        ws.send_text(audio_packet())
        eventually(lambda: status(client, meeting_id), "in_call")

    assert status(client, meeting_id) == "in_call"


def in_call_then_ended(client: TestClient, bots: FakeBots, meeting_id: str, bot_id: str) -> None:
    bots.codes[bot_id] = ["joining_call", "in_call_recording"]
    eventually(lambda: status(client, meeting_id), "in_call")
    bots.codes[bot_id] += ["call_ended", "done"]
    eventually(lambda: status(client, meeting_id), "ended")


def test_an_ended_meeting_refuses_further_ingest(client: TestClient, bots: FakeBots) -> None:
    meeting_id, bot_id = join(client, bots)
    in_call_then_ended(client, bots, meeting_id, bot_id)

    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(bots.ingest_paths[bot_id]) as ws,
    ):
        ws.send_text(audio_packet())

    assert status(client, meeting_id) == "ended"


def test_meetings_active_before_a_restart_are_still_followed(
    settings: Settings, bots: FakeBots
) -> None:
    with app_client(settings.model_copy(update={"bot_status_poll_s": 3600.0})) as before:
        meeting_id, bot_id = join(before, bots)
        cookies = dict(before.cookies)
    bots.codes[bot_id] = ["joining_call", "in_call_recording"]

    with app_client(settings) as after:
        after.cookies.update(cookies)
        eventually(lambda: status(after, meeting_id), "in_call")


def test_deleting_a_meeting_whose_bot_already_left_does_not_ask_it_to_leave(
    client: TestClient, bots: FakeBots
) -> None:
    meeting_id, bot_id = join(client, bots)
    in_call_then_ended(client, bots, meeting_id, bot_id)

    response = client.delete(f"/api/meetings/{meeting_id}")

    assert response.status_code == 204
    assert bots.left == []


def test_deleting_a_failed_meeting_whose_bot_is_somehow_in_call_asks_it_to_leave(
    client: TestClient, bots: FakeBots
) -> None:
    meeting_id, bot_id = join(client, bots)
    bots.codes[bot_id] = ["joining_call", "fatal"]
    eventually(lambda: status(client, meeting_id), "failed")
    bots.codes[bot_id] = ["joining_call", "in_call_recording"]

    response = client.delete(f"/api/meetings/{meeting_id}")

    assert response.status_code == 204
    assert bots.left == [bot_id]
