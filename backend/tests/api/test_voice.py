"""Voice (ADR 0015): the Owner's switch on joining, the Output Media page Recall loads as the
Agent's camera, and the page's websocket, open only to a live meeting's voice token."""

import struct
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from app.api.ingest import redacted
from app.core.config import Settings
from app.meetings.disclosure import AI_DISCLAIMER, PROCESSING
from tests.api.conftest import (
    FRONTEND_BASE,
    PUBLIC_BASE,
    an_email,
    build_app,
    eventually,
    join,
    make_settings,
    sign_in,
)
from tests.fakes.recall import FakeBots

POLL_S = 0.02


@pytest.fixture
def client(database_url: str) -> Iterator[TestClient]:
    settings = make_settings(database_url)
    app = build_app(settings, agent_poll_interval_s=POLL_S)
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        yield client


def page_path(bot: dict[str, Any]) -> str:
    url: str = bot["output_media"]["camera"]["config"]["url"]
    assert url.startswith(PUBLIC_BASE + "/voice/")
    return url.removeprefix(PUBLIC_BASE)


def test_voice_is_on_unless_the_owner_turns_it_off(client: TestClient, bots: FakeBots) -> None:
    sign_in(client, an_email(), name="Asha Rao")

    meeting = join(client)

    assert meeting["voice"] is True
    _, bot = bots.last()
    assert bot["variant"]["google_meet"] == "web_4_core"
    assert bot["chat"]["on_bot_join"]["message"] == (
        "CoCall is transcribing this meeting for Asha Rao."
        + PROCESSING
        + ' Say "Hey CoCall" to ask me something.'
        + AI_DISCLAIMER
    )


def test_with_voice_off_the_agent_is_sent_as_before(client: TestClient, bots: FakeBots) -> None:
    sign_in(client, an_email(), name="Asha Rao")

    meeting = join(client, voice=False)

    assert meeting["voice"] is False
    _, bot = bots.last()
    assert "output_media" not in bot
    assert "automatic_video_output" in bot
    assert bot["chat"]["on_bot_join"]["message"] == (
        "CoCall is transcribing this meeting for Asha Rao." + PROCESSING + AI_DISCLAIMER
    )


def test_with_recall_transcribing_voice_is_off_whatever_the_owner_asks(
    database_url: str, bots: FakeBots
) -> None:
    """The Wake Phrase is heard only in Sarvam's text, so Recall's fallback can't hear it."""
    settings = make_settings(database_url, transcription_source="recall")
    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as client:
        sign_in(client, an_email(), name="Asha Rao")

        meeting = join(client, voice=True)

    assert meeting["voice"] is False
    _, bot = bots.last()
    assert "output_media" not in bot
    assert bot["chat"]["on_bot_join"]["message"] == (
        "CoCall is transcribing this meeting for Asha Rao." + PROCESSING + AI_DISCLAIMER
    )


def test_each_meeting_has_its_own_unguessable_voice_page_apart_from_its_ingest_token(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())
    join(client)
    sign_in(client, an_email())
    join(client)

    tokens = [page_path(bot).removeprefix("/voice/") for bot in bots.bodies.values()]
    ingest = [
        bot["recording_config"]["realtime_endpoints"][0]["url"].rsplit("/", 1)[1]
        for bot in bots.bodies.values()
    ]
    assert tokens[0] != tokens[1]
    assert all(len(token) >= 32 for token in tokens)
    assert not set(tokens) & set(ingest)


def test_the_page_is_served_to_recall_without_meeting_data_or_caching(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email(), name="Asha Rao")
    meeting = join(client)
    _, bot = bots.last()

    response = client.get(page_path(bot))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    # Its URL is its token: no request it makes may carry it on.
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "Transcribing" in response.text
    assert "Asha" not in response.text
    assert meeting["id"] not in response.text
    assert "<script src=" not in response.text


def test_an_unknown_voice_token_gets_no_page_and_no_socket(client: TestClient) -> None:
    assert client.get("/voice/not-a-token").status_code == 404
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        client.websocket_connect("/voice/not-a-token/ws") as page,
    ):
        page.receive_json()
    assert refused.value.code == 1008


def test_a_meeting_without_voice_has_no_page(client: TestClient, bots: FakeBots) -> None:
    sign_in(client, an_email())
    join(client, voice=False)

    # Its ingest token is no voice token.
    _, bot = bots.last()
    ingest_token = bot["recording_config"]["realtime_endpoints"][0]["url"].rsplit("/", 1)[1]
    assert client.get(f"/voice/{ingest_token}").status_code == 404


def test_the_page_socket_is_told_the_agents_state_on_connecting(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())
    join(client)
    _, bot = bots.last()

    with client.websocket_connect(page_path(bot) + "/ws") as page:
        assert page.receive_json() == {"type": "state", "state": "idle"}


def test_the_page_of_a_meeting_that_is_over_is_refused(client: TestClient, bots: FakeBots) -> None:
    sign_in(client, an_email())
    meeting = join(client)
    bot_id, bot = bots.last()

    def status() -> str:
        return client.get(f"/api/meetings/{meeting['id']}").json()["status"]

    bots.codes[bot_id] = ["in_call_recording"]
    eventually(status, "in_call")
    bots.codes[bot_id].append("call_ended")
    eventually(status, "ended")

    assert client.get(page_path(bot)).status_code == 404
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        client.websocket_connect(page_path(bot) + "/ws") as page,
    ):
        page.receive_json()
    assert refused.value.code == 1008


def test_the_page_of_a_deleted_meeting_is_refused(client: TestClient, bots: FakeBots) -> None:
    sign_in(client, an_email())
    meeting = join(client)
    _, bot = bots.last()

    assert client.delete(f"/api/meetings/{meeting['id']}").status_code == 204

    assert client.get(page_path(bot)).status_code == 404


def test_in_development_the_owner_can_play_a_test_tone_through_the_page(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())
    meeting = join(client)
    _, bot = bots.last()

    with client.websocket_connect(page_path(bot) + "/ws") as page:
        page.receive_json()
        response = client.post(f"/api/meetings/{meeting['id']}/voice/test-tone")
        assert response.status_code == 204
        frame = page.receive_bytes()

    (segment,) = struct.unpack(">I", frame[:4])
    assert segment >= 1
    assert len(frame) > 4 and (len(frame) - 4) % 2 == 0


def test_the_test_tone_is_refused_for_a_meeting_without_voice(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())
    meeting = join(client, voice=False)

    response = client.post(f"/api/meetings/{meeting['id']}/voice/test-tone")

    assert response.status_code == 409


def test_outside_development_there_is_no_test_tone(database_url: str, bots: FakeBots) -> None:
    settings: Settings = make_settings(
        database_url,
        app_env="production",
        aws_access_key_id="key",
        aws_secret_access_key=SecretStr("secret"),
        materials_bucket="bucket",
        knowledge_base_id="kb",
        knowledge_base_data_source_id="ds",
        tinyfish_api_key=SecretStr("tinyfish"),
    )
    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as client:
        sign_in(client, an_email())
        meeting = join(client)

        response = client.post(f"/api/meetings/{meeting['id']}/voice/test-tone")

    assert response.status_code == 404


def test_voice_and_ingest_tokens_are_kept_out_of_server_logs() -> None:
    line = 'GET /voice/s3cret-token HTTP/1.1" and /voice/s3cret-token/ws and /recall/realtime/abc'

    assert redacted(line) == (
        'GET /voice/<token> HTTP/1.1" and /voice/<token>/ws and /recall/realtime/<token>'
    )


# The Panel's hold on the voice (ticket 36): mute, and the state shown live.


def open_live(client: TestClient, meeting_id: str) -> Any:
    cookie = "; ".join(f"{name}={value}" for name, value in client.cookies.items())
    return client.websocket_connect(
        f"/api/meetings/{meeting_id}/transcript/live",
        headers={"cookie": cookie, "origin": FRONTEND_BASE},
    )


def test_the_owner_mutes_and_unmutes_the_voice_and_the_panel_sees_it_live(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())
    meeting = join(client)
    _, bot = bots.last()

    with (
        client.websocket_connect(page_path(bot) + "/ws") as page,
        open_live(client, meeting["id"]) as panel,
    ):
        assert page.receive_json() == {"type": "state", "state": "idle"}
        assert panel.receive_json() == {"type": "subscribed"}
        assert panel.receive_json() == {"type": "voice", "state": "idle"}

        muted = client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": True})
        assert muted.status_code == 200
        assert muted.json() == {"state": "muted", "muted": True}
        assert panel.receive_json() == {"type": "voice", "state": "muted"}
        assert page.receive_json() == {"type": "state", "state": "muted"}

        again = client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": True})
        assert again.json() == {"state": "muted", "muted": True}

        unmuted = client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": False})
        assert unmuted.json() == {"state": "idle", "muted": False}
        assert panel.receive_json() == {"type": "voice", "state": "idle"}


def test_a_page_connecting_while_muted_is_told_so(client: TestClient, bots: FakeBots) -> None:
    sign_in(client, an_email())
    meeting = join(client)
    _, bot = bots.last()
    client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": True})

    with client.websocket_connect(page_path(bot) + "/ws") as page:
        assert page.receive_json() == {"type": "state", "state": "muted"}


def test_mutes_survive_a_restart_of_the_backend(database_url: str, bots: FakeBots) -> None:
    """A deploy mid-call must not quietly let the Agent answer again (security review F5)."""
    settings = make_settings(database_url)
    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as before:
        sign_in(before, an_email())
        meeting = join(before)
        before.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": True})
        before.post(f"/api/meetings/{meeting['id']}/chat/mute", json={"muted": True})
        cookies = dict(before.cookies)
    _, bot = bots.last()

    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as after:
        after.cookies.update(cookies)
        chat = after.get(f"/api/meetings/{meeting['id']}/chat").json()
        with after.websocket_connect(page_path(bot) + "/ws") as page:
            voice = page.receive_json()

    assert chat == {"muted": True}
    assert voice == {"type": "state", "state": "muted"}


def test_a_meeting_that_is_over_has_nothing_to_mute(client: TestClient, bots: FakeBots) -> None:
    sign_in(client, an_email())
    meeting = join(client)
    bot_id, _ = bots.last()
    bots.codes[bot_id] = ["joining_call", "in_call_recording", "call_ended"]
    eventually(
        lambda: (
            client.get(f"/api/meetings/{meeting['id']}").json()["status"] in ("ended", "failed")
        ),
        True,
    )

    voice = client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": True})
    chat = client.post(f"/api/meetings/{meeting['id']}/chat/mute", json={"muted": True})

    assert (voice.status_code, chat.status_code) == (409, 409)


def test_a_delegate_can_mute_but_nobody_else_can(client: TestClient, bots: FakeBots) -> None:
    owner = an_email()
    sign_in(client, owner)
    meeting = join(client)
    delegate = an_email()
    assert client.post(
        f"/api/meetings/{meeting['id']}/delegates", json={"email": delegate}
    ).is_success

    sign_in(client, delegate)
    by_delegate = client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": True})
    sign_in(client, an_email())
    by_stranger = client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": False})

    assert by_delegate.status_code == 200
    assert by_stranger.status_code == 404


def test_a_meeting_without_voice_has_nothing_to_mute_and_no_voice_state(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())
    meeting = join(client, voice=False)

    response = client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": True})
    with open_live(client, meeting["id"]) as panel:
        assert panel.receive_json() == {"type": "subscribed"}
        client.post(f"/api/meetings/{meeting['id']}/voice/mute", json={"muted": True})
        client.post(f"/api/meetings/{meeting['id']}/chat/mute", json={"muted": True})
        # The next thing the Panel hears is the chat's change: no voice state came before it.
        assert panel.receive_json()["type"] == "chat_changed"

    assert response.status_code == 409
