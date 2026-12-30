from uuid import UUID

import pytest
import respx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.meetings.disclosure import AI_DISCLAIMER, PROCESSING
from tests.api.conftest import (
    FRONTEND_BASE,
    MEET,
    PUBLIC_BASE,
    RECALL_BASE,
    an_email,
    build_app,
    join,
    join_meeting,
    sign_in,
)
from tests.fakes.recall import FakeBots
from tests.materials.fake_knowledge_base import FakeKnowledgeBase

ANOTHER_CALL = "https://meet.google.com/kfm-qrst-uvw"


def test_joining_sends_the_agent_with_a_disclosure_notice_naming_the_owner(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email(), name="Asha Rao")

    response = client.post("/api/meetings", json={"url": MEET, "voice": False})
    assert response.status_code == 201, response.text
    meeting = response.json()

    assert meeting["url"] == MEET
    assert meeting["platform"] == "google_meet"
    assert meeting["status"] == "joining"
    [bot] = list(bots.bodies.values())
    assert bot["meeting_url"] == MEET
    assert bot["chat"]["on_bot_join"]["message"] == (
        "CoCall is transcribing this meeting for Asha Rao." + PROCESSING + AI_DISCLAIMER
    )


def test_an_owner_without_a_name_is_never_named_by_their_email(
    client: TestClient, bots: FakeBots
) -> None:
    email = an_email()
    sign_in(client, email, name="")

    client.post("/api/meetings", json={"url": MEET, "voice": False})

    [bot] = list(bots.bodies.values())
    notice = bot["chat"]["on_bot_join"]["message"]
    assert email not in notice
    assert notice == "CoCall is transcribing this meeting." + PROCESSING + AI_DISCLAIMER


def test_each_meeting_streams_audio_to_its_own_unguessable_ingest_address(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())

    join(client)
    join(client, ANOTHER_CALL)

    ingest_urls = [
        bot["recording_config"]["realtime_endpoints"][0]["url"] for bot in bots.bodies.values()
    ]
    prefix = PUBLIC_BASE.replace("https://", "wss://") + "/recall/realtime/"
    assert all(url.startswith(prefix) for url in ingest_urls)
    tokens = [url.removeprefix(prefix) for url in ingest_urls]
    assert tokens[0] != tokens[1]
    assert all(len(token) >= 32 for token in tokens)


def test_the_owner_sees_their_meetings_newest_first_with_status(
    client: TestClient, bots: FakeBots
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
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())
    meeting = join(client)

    sign_in(client, an_email(), name="Mallory")

    assert client.get("/api/meetings").json() == []
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/call/1",
        "not a url",
        "http://meet.google.com.evil.example/abc",
        # Python reads the host as zoom.us; a browser goes to evil.example.
        "https://evil.example\\@zoom.us/j/1",
        "https://evil.example\\.zoom.us/j/1",
        "https://someone@zoom.us/j/1",
        "https://zoom.us\tevil/j/1",
        "https://[zoom.us/j/1",
    ],
)
def test_a_link_that_is_not_meet_zoom_or_teams_is_refused(
    client: TestClient, bots: FakeBots, url: str
) -> None:
    sign_in(client, an_email())

    response = client.post("/api/meetings", json={"url": url})

    assert response.status_code == 422
    assert "meeting link" in response.json()["detail"]
    assert not bots.bodies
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
    [("GET", "/api/meetings"), ("POST", "/api/meetings"), ("GET", f"/api/meetings/{UUID(int=1)}")],
)
def test_meetings_need_a_signed_in_user(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, json={"url": MEET})

    assert response.status_code == 401


def test_an_owner_with_the_agent_in_as_many_meetings_as_allowed_is_told_why_not_another(
    settings: Settings, knowledge_base: FakeKnowledgeBase, bots: FakeBots
) -> None:
    limited = settings.model_copy(update={"active_meetings_per_owner": 1})
    with TestClient(build_app(limited, knowledge_base), base_url=FRONTEND_BASE) as client:
        sign_in(client, an_email())
        join(client)

        refused = client.post("/api/meetings", json={"url": ANOTHER_CALL})

    assert refused.status_code == 409
    assert "already in 1 of your meetings" in refused.json()["detail"]
    assert len(bots.bodies) == 1


def test_an_owner_past_the_joins_an_hour_is_told_when_to_try_again(
    settings: Settings, knowledge_base: FakeKnowledgeBase, bots: FakeBots
) -> None:
    limited = settings.model_copy(update={"joins_per_hour": 1})
    with TestClient(build_app(limited, knowledge_base), base_url=FRONTEND_BASE) as client:
        sign_in(client, an_email())
        join(client)

        refused = client.post("/api/meetings", json={"url": ANOTHER_CALL})

    assert refused.status_code == 429
    assert refused.json()["detail"].endswith("Please try again in about an hour.")
    assert 3_500 < int(refused.headers["retry-after"]) <= 3_600
    assert len(bots.bodies) == 1


def test_the_owner_marks_and_unmarks_a_participant_as_their_side(settings: Settings) -> None:
    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as client:
        meeting_id, _, _ = join_meeting(client)
        side = f"/api/meetings/{meeting_id}/owners-side"

        marked = client.put(f"{side}/100", json={"on": True})
        again = client.put(f"{side}/100", json={"on": True})
        also = client.put(f"{side}/7", json={"on": True})
        unmarked = client.put(f"{side}/100", json={"on": False})
        shown = client.get(f"/api/meetings/{meeting_id}")

    assert marked.status_code == 200, marked.text
    assert marked.json()["owners_side"] == again.json()["owners_side"] == ["100"]
    assert also.json()["owners_side"] == ["100", "7"]
    assert unmarked.json()["owners_side"] == shown.json()["owners_side"] == ["7"]


def test_joining_a_call_the_agent_is_already_in_gives_that_meeting_back(
    client: TestClient, bots: FakeBots
) -> None:
    sign_in(client, an_email())
    first = join(client)

    assert join(client, f"{MEET}?authuser=1")["id"] == first["id"]
    assert len(bots.bodies) == 1


def test_a_colleague_joining_the_same_call_opens_the_owners_meeting_as_a_delegate(
    client: TestClient, bots: FakeBots
) -> None:
    asha = an_email()
    ravi = f"ravi@{asha.partition('@')[2]}"
    sign_in(client, asha)
    first = join(client)
    sign_in(client, ravi)

    shared = join(client)

    assert (shared["id"], shared["role"], shared["delegates"]) == (first["id"], "delegate", [ravi])
    assert client.get(f"/api/meetings/{first['id']}/transcript").status_code == 200
    assert len(bots.bodies) == 1


@pytest.mark.parametrize(
    ("url", "platform"),
    [
        ("https://meet.google.com/", "Google Meet"),
        ("https://zoom.us/pricing", "Zoom"),
        ("https://teams.microsoft.com/v2/", "Microsoft Teams"),
    ],
)
def test_a_link_to_the_right_site_but_no_call_is_refused_without_costing_a_join(
    settings: Settings, bots: FakeBots, url: str, platform: str
) -> None:
    limited = settings.model_copy(update={"joins_per_hour": 1})
    with TestClient(build_app(limited), base_url=FRONTEND_BASE) as client:
        sign_in(client, an_email())
        for _ in range(2):
            response = client.post("/api/meetings", json={"url": url})
            assert response.status_code == 422
            assert f"That {platform} link doesn't lead to a meeting" in response.json()["detail"]
        assert client.get("/api/meetings").json() == []
        join(client)


def test_a_link_recall_refuses_is_said_to_be_the_links_fault_not_an_outage(
    client: TestClient,
) -> None:
    sign_in(client, an_email())
    with respx.mock(base_url=RECALL_BASE) as recall:
        recall.post("/bot/").respond(400, json={"meeting_url": ["invalid"]})
        response = client.post("/api/meetings", json={"url": MEET})

    assert response.status_code == 422
    assert "couldn't use that meeting link" in response.json()["detail"]
    [meeting] = client.get("/api/meetings").json()
    assert meeting["failure_reason"] == "CoCall couldn't use the meeting link."


def test_a_join_that_sent_no_agent_doesnt_count_against_the_hour(
    settings: Settings, bots: FakeBots
) -> None:
    limited = settings.model_copy(update={"joins_per_hour": 1})
    with TestClient(build_app(limited), base_url=FRONTEND_BASE) as client:
        sign_in(client, an_email())
        bots.create_status = 507
        for _ in range(2):
            assert client.post("/api/meetings", json={"url": MEET}).status_code == 502
        bots.create_status = 201
        join(client)


def test_changing_ones_email_keeps_ones_meetings(client: TestClient, bots: FakeBots) -> None:
    sign_in(client, an_email(), user_id="user_changing")
    meeting = join(client)

    sign_in(client, an_email(), user_id="user_changing")

    [kept] = client.get("/api/meetings").json()
    assert (kept["id"], kept["role"]) == (meeting["id"], "owner")


def test_changing_ones_email_keeps_meetings_shared_with_one_and_nobody_elses(
    client: TestClient, bots: FakeBots
) -> None:
    owner, before, after = an_email(), an_email(), an_email()
    sign_in(client, before, user_id="user_moving")
    assert client.get("/api/me").status_code == 200
    sign_in(client, owner)
    kept, taken_away = join(client), join(client, "https://meet.google.com/xyz-abcd-efg")
    for meeting in (kept, taken_away):
        added = client.post(f"/api/meetings/{meeting['id']}/delegates", json={"email": before})
        assert added.is_success
    assert client.delete(f"/api/meetings/{taken_away['id']}/delegates/{before}").is_success

    sign_in(client, after, user_id="user_moving")

    assert [m["id"] for m in client.get("/api/meetings").json()] == [kept["id"]]
    # Whoever has the old address next gets nothing of theirs.
    sign_in(client, before, user_id="user_next_holder")
    assert client.get("/api/meetings").json() == []
    sign_in(client, owner)
    assert client.get(f"/api/meetings/{kept['id']}").json()["delegates"] == [after]
