"""A meeting's status follows its bot as the bridge reports it, while the meeting is active."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings
from tests.api.conftest import (
    FRONTEND_BASE,
    build_app,
    eventually,
    make_settings,
    owner_joins,
)
from tests.fakes.recall import FakeBots
from tests.fakes.speech import EchoSpeech
from tests.recall.packets import audio_packet

POLL_S = 0.02


@pytest.fixture
def settings(database_url: str) -> Settings:
    return make_settings(database_url)


def app_client(settings: Settings) -> TestClient:
    return app_client_polling(settings, POLL_S)


def app_client_polling(settings: Settings, poll_s: float) -> TestClient:
    app = build_app(settings, speech=EchoSpeech(), agent_poll_interval_s=poll_s)
    return TestClient(app, base_url=FRONTEND_BASE)


@pytest.fixture
def client(settings: Settings, bots: FakeBots) -> Iterator[TestClient]:
    with app_client(settings) as client:
        yield client


def join(client: TestClient, bots: FakeBots) -> tuple[str, str]:
    """Join as a new Owner; return the meeting id and the id of the bot sent."""
    meeting = owner_joins(client)
    return meeting["id"], bots.last()[0]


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

    with client.websocket_connect(bots.ingest_path(bot_id)) as ws:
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
        client.websocket_connect(bots.ingest_path(bot_id)) as ws,
    ):
        ws.send_text(audio_packet())

    assert status(client, meeting_id) == "ended"


def test_meetings_active_before_a_restart_are_still_followed(
    settings: Settings, bots: FakeBots
) -> None:
    with app_client_polling(settings, 3600.0) as before:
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
    assert bot_id not in bots.left


def test_deleting_a_failed_meeting_whose_bot_is_somehow_in_call_asks_it_to_leave(
    client: TestClient, bots: FakeBots
) -> None:
    meeting_id, bot_id = join(client, bots)
    bots.codes[bot_id] = ["joining_call", "fatal"]
    eventually(lambda: status(client, meeting_id), "failed")
    bots.codes[bot_id] = ["joining_call", "in_call_recording"]

    response = client.delete(f"/api/meetings/{meeting_id}")

    assert response.status_code == 204
    assert bots.left.count(bot_id) == 1


def test_the_bots_own_times_are_the_meetings_start_and_end(
    client: TestClient, bots: FakeBots
) -> None:
    meeting_id, bot_id = join(client, bots)
    bots.times = {"in_call_recording": "2026-12-01T13:33:20Z", "call_ended": "2026-12-01T14:56:11Z"}
    bots.codes[bot_id] = ["joining_call", "in_call_recording"]
    eventually(lambda: status(client, meeting_id), "in_call")

    bots.codes[bot_id] += ["call_ended", "done"]

    eventually(lambda: status(client, meeting_id), "ended")
    ended = meeting(client, meeting_id)
    assert ended["started_at"].startswith("2026-12-01T13:33:20")
    assert ended["ended_at"].startswith("2026-12-01T14:56:11")


@pytest.mark.parametrize(
    ("codes", "sub_code", "reason"),
    [
        (
            ["joining_call", "in_waiting_room", "call_ended"],
            "timeout_exceeded_waiting_room",
            "Nobody let CoCall in from the waiting room in time.",
        ),
        (
            ["joining_call", "fatal"],
            "meeting_password_incorrect",
            "The meeting link didn't have the right passcode.",
        ),
        (["joining_call", "fatal"], "something_new", "CoCall couldn't get into the call."),
        (
            ["joining_call", "in_call_recording", "fatal"],
            "bot_errored",
            "CoCall dropped out of the call because of a technical problem.",
        ),
    ],
)
def test_a_failed_meeting_says_why_in_one_plain_sentence(
    client: TestClient, bots: FakeBots, codes: list[str], sub_code: str, reason: str
) -> None:
    meeting_id, bot_id = join(client, bots)
    if "in_call_recording" in codes:
        bots.codes[bot_id] = codes[:-1]
        eventually(lambda: status(client, meeting_id), "in_call")
    bots.sub_codes = {codes[-1]: sub_code}
    bots.codes[bot_id] = codes

    eventually(lambda: status(client, meeting_id), "failed")
    assert meeting(client, meeting_id)["failure_reason"] == reason


def test_an_ended_meeting_has_no_failure_reason(client: TestClient, bots: FakeBots) -> None:
    meeting_id, bot_id = join(client, bots)
    bots.sub_codes = {"call_ended": "bot_kicked_from_call"}
    in_call_then_ended(client, bots, meeting_id, bot_id)

    assert meeting(client, meeting_id)["failure_reason"] is None


def test_a_meeting_in_call_with_no_audio_coming_in_says_it_isnt_heard(
    client: TestClient, bots: FakeBots, monkeypatch: pytest.MonkeyPatch
) -> None:
    meeting_id, bot_id = join(client, bots)
    assert meeting(client, meeting_id)["hearing"]
    bots.codes[bot_id] = ["in_call_recording"]
    eventually(lambda: status(client, meeting_id), "in_call")
    assert meeting(client, meeting_id)["hearing"]

    monkeypatch.setattr("app.recall.RecallMessages.reconnects_within", timedelta(0))
    assert not meeting(client, meeting_id)["hearing"]
    [listed] = client.get("/api/meetings").json()
    assert not listed["hearing"]

    with client.websocket_connect(bots.ingest_path(bot_id)):
        eventually(lambda: meeting(client, meeting_id)["hearing"], True)


def test_deleting_while_joining_keeps_recalling_an_agent_that_wouldnt_leave(
    client: TestClient, bots: FakeBots
) -> None:
    meeting_id, bot_id = join(client, bots)
    bots.codes[bot_id] = ["joining_call"]
    bots.leave_status = 500

    assert client.delete(f"/api/meetings/{meeting_id}?permanently=true").status_code == 204
    assert client.get(f"/api/meetings/{meeting_id}").status_code == 404
    bots.leave_status = 200

    eventually(lambda: bot_id in bots.left, True)
