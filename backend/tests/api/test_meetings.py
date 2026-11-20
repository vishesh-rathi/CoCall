import json
from collections.abc import Iterator
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from tests.api.conftest import PUBLIC_BASE, RECALL_BASE, sign_in

MEET = "https://meet.google.com/abc-defg-hij"


def an_email() -> str:
    return f"{uuid4().hex[:12]}@example.com"


@pytest.fixture
def recall() -> Iterator[respx.Route]:
    with respx.mock(base_url=RECALL_BASE, assert_all_called=False) as router:
        yield router.post("/bot/").mock(side_effect=a_new_bot)


def a_new_bot(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(201, json={"id": str(uuid4()), "status_changes": []})


def bot_requests(recall: respx.Route) -> list[dict[str, Any]]:
    calls = cast(list[respx.models.Call], recall.calls)
    return [json.loads(call.request.content) for call in calls]


def join(client: TestClient, url: str = MEET) -> dict[str, Any]:
    response = client.post("/api/meetings", json={"url": url})
    assert response.status_code == 201, response.text
    return response.json()


def test_joining_sends_the_agent_with_a_disclosure_notice_naming_the_owner(
    client: TestClient, recall: respx.Route
) -> None:
    sign_in(client, an_email(), name="Asha Rao")

    meeting = join(client)

    assert meeting["url"] == MEET
    assert meeting["platform"] == "google_meet"
    assert meeting["status"] == "joining"
    [bot] = bot_requests(recall)
    assert bot["meeting_url"] == MEET
    assert bot["chat"]["on_bot_join"]["message"] == (
        "CoCall is transcribing this meeting for Asha Rao."
    )


def test_each_meeting_streams_audio_to_its_own_unguessable_ingest_address(
    client: TestClient, recall: respx.Route
) -> None:
    sign_in(client, an_email())

    join(client)
    join(client)

    ingest_urls = [
        bot["recording_config"]["realtime_endpoints"][0]["url"] for bot in bot_requests(recall)
    ]
    prefix = PUBLIC_BASE.replace("https://", "wss://") + "/recall/realtime/"
    assert all(url.startswith(prefix) for url in ingest_urls)
    tokens = [url.removeprefix(prefix) for url in ingest_urls]
    assert tokens[0] != tokens[1]
    assert all(len(token) >= 32 for token in tokens)


def test_the_owner_sees_their_meetings_newest_first_with_status(
    client: TestClient, recall: respx.Route
) -> None:
    sign_in(client, an_email())
    first = join(client, "https://zoom.us/j/123456789")
    second = join(client, "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc")

    meetings = client.get("/api/meetings").json()

    assert [(m["id"], m["platform"], m["status"]) for m in meetings] == [
        (second["id"], "teams", "joining"),
        (first["id"], "zoom", "joining"),
    ]
    assert client.get(f"/api/meetings/{first['id']}").json() == first


def test_someone_who_is_not_the_owner_cannot_see_the_meeting(
    client: TestClient, recall: respx.Route
) -> None:
    sign_in(client, an_email())
    meeting = join(client)

    sign_in(client, an_email(), name="Mallory")

    assert client.get("/api/meetings").json() == []
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404


def test_an_unknown_meeting_is_not_found(client: TestClient) -> None:
    sign_in(client, an_email())

    assert client.get(f"/api/meetings/{uuid4()}").status_code == 404


@pytest.mark.parametrize(
    "url",
    ["https://example.com/call/1", "not a url", "http://meet.google.com.evil.example/abc"],
)
def test_a_link_that_is_not_meet_zoom_or_teams_is_refused(
    client: TestClient, recall: respx.Route, url: str
) -> None:
    sign_in(client, an_email())

    response = client.post("/api/meetings", json={"url": url})

    assert response.status_code == 422
    assert not recall.calls
    assert client.get("/api/meetings").json() == []


def test_when_recall_refuses_the_meeting_is_recorded_as_failed(client: TestClient) -> None:
    sign_in(client, an_email())

    with respx.mock(base_url=RECALL_BASE) as recall:
        recall.post("/bot/").respond(507, text="no bots available")
        response = client.post("/api/meetings", json={"url": MEET})

    assert response.status_code == 502
    [meeting] = client.get("/api/meetings").json()
    assert meeting["status"] == "failed"


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/meetings"), ("POST", "/api/meetings"), ("GET", f"/api/meetings/{uuid4()}")],
)
def test_meetings_need_a_signed_in_user(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, json={"url": MEET})

    assert response.status_code == 401
