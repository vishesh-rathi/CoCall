import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.deps import Services
from app.api.errors import CANT_CHECK_SIGN_IN
from app.clerk import SESSION_COOKIE
from app.core.config import Settings
from app.core.identity import IdentityUnavailableError
from app.meetings import service as meetings_service
from app.transcript.model import Participant, Utterance
from tests.api.conftest import (
    FRONTEND_BASE,
    TokenIsIdentity,
    build_app,
    eventually,
    join_meeting,
    open_live,
    sign_in,
    sign_out,
    spoken,
    subscribed,
)
from tests.fakes.speech import EchoSpeech
from tests.fakes.transliterator import FakeTransliterator
from tests.recall.packets import audio_packet

POLICY_VIOLATION = 1008
TRY_AGAIN_LATER = 1013
SIGNED_OUT = 4401
AGENT = Participant(key="cocall-agent", name="CoCall")


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(
        build_app(settings, speech=EchoSpeech()),
        base_url=FRONTEND_BASE,
    ) as client:
        yield client


def test_the_owner_sees_each_utterance_live_with_speaker_time_and_text(
    client: TestClient,
) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)

    with open_live(client, meeting_id) as frontend:
        subscribed(frontend)
        with client.websocket_connect(ingest_path) as recall:
            recall.send_text(audio_packet(name="Asha", pcm=b"Pricing pe baat karte hain"))
            message = frontend.receive_json()

    assert message["type"] == "utterance"
    utterance = message["utterance"]
    assert utterance["speaker"] == "Asha"
    assert utterance["speaker_key"]
    assert utterance["text"] == "Pricing pe baat karte hain"
    assert utterance["started_at"] == "2026-11-20T10:15:30.250000Z"
    assert isinstance(utterance["id"], int)


def test_each_utterance_comes_in_both_scripts(settings: Settings) -> None:
    app = build_app(
        settings,
        speech=EchoSpeech(),
        transliterator=FakeTransliterator(latin={"नमस्ते सबको!": "Namaste sabko"}),
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id, ingest_path, _ = join_meeting(client)
        with client.websocket_connect(ingest_path) as recall:
            recall.send_text(audio_packet(name="Asha", pcm="नमस्ते सबको!".encode()))
            eventually(lambda: len(spoken(client, meeting_id)), 1)

        [utterance] = client.get(f"/api/meetings/{meeting_id}/transcript").json()["utterances"]

    assert utterance["text"] == "नमस्ते सबको!"
    assert utterance["code_mixed_text"] == "Namaste sabko"


def test_a_live_utterance_has_the_id_the_stored_transcript_gives_it(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)
    with client.websocket_connect(ingest_path) as recall:
        recall.send_text(audio_packet(name="Asha", pcm=b"Before the app opened!"))
        eventually(lambda: len(spoken(client, meeting_id)), 1)

        with open_live(client, meeting_id) as frontend:
            subscribed(frontend)
            recall.send_text(audio_packet(name="Ravi", pcm=b"After!"))
            live = frontend.receive_json()["utterance"]

    stored = client.get(f"/api/meetings/{meeting_id}/transcript").json()["utterances"]
    assert [u["text"] for u in stored] == ["Before the app opened!", "After!"]
    assert stored[1] == live


def test_the_agents_spoken_answer_is_flagged_live_and_stored(settings: Settings) -> None:
    app = build_app(settings, speech=EchoSpeech())
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        services = cast(Services, app.state.services)
        meeting_id, _, _ = join_meeting(client)
        at = datetime(2026, 11, 20, 10, 16, tzinfo=UTC)
        answer = Utterance(
            meeting_id, AGENT, at, at, "Delivery is in two weeks.", "en-IN", by_agent=True
        )

        with open_live(client, meeting_id) as frontend:
            subscribed(frontend)
            assert client.portal is not None
            client.portal.call(services.ingest.recorder.accept, answer)
            live = frontend.receive_json()["utterance"]

        [stored] = client.get(f"/api/meetings/{meeting_id}/transcript").json()["utterances"]

    assert stored == live
    assert stored["speaker"] == "CoCall"
    assert stored["by_agent"] is True


def test_a_participants_utterance_is_not_the_agents(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)
    with client.websocket_connect(ingest_path) as recall:
        recall.send_text(audio_packet(name="Asha", pcm=b"Hey CoCall"))
        eventually(lambda: len(spoken(client, meeting_id)), 1)

    [utterance] = client.get(f"/api/meetings/{meeting_id}/transcript").json()["utterances"]
    assert utterance["by_agent"] is False


def test_a_delegate_sees_the_transcript_live_and_stored(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)
    delegate = f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com"
    added = client.post(f"/api/meetings/{meeting_id}/delegates", json={"email": delegate})
    assert added.status_code == 200, added.text
    sign_in(client, delegate, name="Ravi Delegate")

    with open_live(client, meeting_id) as frontend:
        subscribed(frontend)
        with client.websocket_connect(ingest_path) as recall:
            recall.send_text(audio_packet(name="Asha", pcm=b"For the Delegate too"))
            assert frontend.receive_json()["utterance"]["text"] == "For the Delegate too"

    assert spoken(client, meeting_id) == [("Asha", "For the Delegate too")]


def test_the_live_transcript_refuses_someone_signed_out(client: TestClient) -> None:
    meeting_id, _, _ = join_meeting(client)
    sign_out(client)

    assert refusal(client, meeting_id) == SIGNED_OUT
    assert refusal(client, uuid4()) == SIGNED_OUT  # nothing said about which meetings exist


def test_the_live_transcript_refuses_anyone_but_the_owner_or_a_delegate(
    client: TestClient,
) -> None:
    meeting_id, _, _ = join_meeting(client)
    sign_in(client, f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com", name="Someone Else")

    assert refusal(client, meeting_id) == POLICY_VIOLATION


def test_the_stored_transcript_is_hidden_from_anyone_but_the_owner_or_a_delegate(
    client: TestClient,
) -> None:
    meeting_id, _, _ = join_meeting(client)
    sign_in(client, f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com", name="Someone Else")

    assert client.get(f"/api/meetings/{meeting_id}/transcript").status_code == 404
    sign_out(client)
    assert client.get(f"/api/meetings/{meeting_id}/transcript").status_code == 401


def test_the_live_transcript_refuses_a_page_from_another_origin(client: TestClient) -> None:
    meeting_id, _, _ = join_meeting(client)

    assert refusal(client, meeting_id, origin="https://evil.example") == POLICY_VIOLATION


@pytest.fixture
def quick_recheck(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(meetings_service, "ACCESS_RECHECK_S", 0.05)


@pytest.mark.usefixtures("quick_recheck")
def test_a_removed_delegates_live_transcript_is_closed(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)
    owner = client.cookies[SESSION_COOKIE]
    delegate = f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com"
    client.post(f"/api/meetings/{meeting_id}/delegates", json={"email": delegate})
    sign_in(client, delegate, name="Ravi Delegate")

    with open_live(client, meeting_id) as frontend:
        subscribed(frontend)
        with client.websocket_connect(ingest_path) as recall:
            recall.send_text(audio_packet(name="Asha", pcm=b"Still shared"))
            assert frontend.receive_json()["utterance"]["text"] == "Still shared"
        client.cookies.set(SESSION_COOKIE, owner)
        removed = client.delete(f"/api/meetings/{meeting_id}/delegates/{delegate}")
        assert removed.status_code == 200, removed.text

        with pytest.raises(WebSocketDisconnect) as closed:
            frontend.receive_json()

    assert closed.value.code == POLICY_VIOLATION


@pytest.mark.usefixtures("quick_recheck")
def test_the_live_transcript_of_a_meeting_moved_to_the_trash_is_closed(
    client: TestClient,
) -> None:
    meeting_id, _, _ = join_meeting(client)

    with open_live(client, meeting_id) as frontend:
        subscribed(frontend)
        assert client.delete(f"/api/meetings/{meeting_id}").status_code == 204

        with pytest.raises(WebSocketDisconnect) as closed:
            frontend.receive_json()

    assert closed.value.code == POLICY_VIOLATION


@pytest.mark.usefixtures("quick_recheck")
def test_a_viewer_who_still_may_see_the_meeting_stays_connected(client: TestClient) -> None:
    meeting_id, ingest_path, _ = join_meeting(client)

    with open_live(client, meeting_id) as frontend:
        subscribed(frontend)
        time.sleep(0.3)
        with client.websocket_connect(ingest_path) as recall:
            recall.send_text(audio_packet(name="Asha", pcm=b"After several checks"))
            assert frontend.receive_json()["utterance"]["text"] == "After several checks"


def refusal(client: TestClient, meeting_id: object, origin: str = FRONTEND_BASE) -> int:
    """The close code a refused page sees. The handshake is accepted first: a socket closed
    before it is an HTTP 403 to a browser, which reports 1006 and can't tell refused from down."""
    # Opened first, outside `raises`: a refusal during the handshake fails the test.
    with (
        open_live(client, meeting_id, origin=origin) as frontend,
        pytest.raises(WebSocketDisconnect) as refused,
    ):
        frontend.receive_json()
    return refused.value.code


def test_while_clerk_is_down_the_page_is_told_to_try_again_not_that_its_signed_out(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    meeting_id, _, _ = join_meeting(client)

    async def unavailable(*_: object) -> None:
        raise IdentityUnavailableError("Clerk is down")

    monkeypatch.setattr(TokenIsIdentity, "identify", unavailable)

    assert refusal(client, meeting_id) == TRY_AGAIN_LATER
    response = client.get("/api/meetings")
    assert response.status_code == 503
    assert int(response.headers["retry-after"]) > 0
    assert response.json()["detail"] == CANT_CHECK_SIGN_IN


def test_a_quiet_live_transcript_still_shows_it_is_connected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.transcript.PING_INTERVAL_S", 0.02)
    meeting_id, _, _ = join_meeting(client)

    with open_live(client, meeting_id) as frontend:
        subscribed(frontend)
        assert [frontend.receive_json() for _ in range(2)] == [{"type": "ping"}] * 2
