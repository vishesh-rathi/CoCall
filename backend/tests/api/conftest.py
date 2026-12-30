import base64
import json
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.requests import HTTPConnection
from starlette.testclient import WebSocketTestSession

from app.clerk import SESSION_COOKIE
from app.core.config import Settings
from app.core.identity import Identity
from app.main import Overrides, create_app
from tests.artifacts.fakes import FakeArtifactFiles, FakeWriter
from tests.fakes.recall import FakeBots, recall_serving
from tests.fakes.synthesis import FakeBulbul
from tests.fakes.transliterator import FakeTransliterator
from tests.fakes.web import FakeWeb
from tests.materials.fake_knowledge_base import FakeKnowledgeBase
from tests.verifier.fakes import FixedDecisions

RECALL_BASE = "https://ap-northeast-1.recall.ai/api/v1"
PUBLIC_BASE = "https://cocall.example"
FRONTEND_BASE = "https://app.cocall.example"
INGEST_PREFIX = PUBLIC_BASE.replace("https://", "wss://") + "/recall/realtime/"
MEET = "https://meet.google.com/abc-defg-hij"


@pytest.fixture
def settings(database_url: str) -> Settings:
    return make_settings(database_url)


def make_settings(database_url: str, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "development",
        "database_url": database_url,
        "public_base_url": PUBLIC_BASE,
        "frontend_base_url": FRONTEND_BASE,
        "recall_api_key": SecretStr("recall-test-key"),
        "recall_region_base_url": RECALL_BASE,
        "clerk_secret_key": SecretStr("clerk-test-key"),
        "sarvam_api_key": SecretStr("sarvam-test-key"),
        "openrouter_api_key": SecretStr("openrouter-test-key"),
    }
    return Settings(**(values | overrides))


@pytest.fixture
def knowledge_base() -> FakeKnowledgeBase:
    return FakeKnowledgeBase()


@pytest.fixture
def bots() -> Iterator[FakeBots]:
    """Recall, sending a bot for every meeting joined; each reports what the test gives it."""
    fake = FakeBots()
    with recall_serving(fake, RECALL_BASE):
        yield fake


@pytest.fixture
def bots_in_call(bots: FakeBots) -> FakeBots:
    """Recall, with every bot it sends already in the call."""
    bots.codes_for_new_bots = ["in_call_recording"]
    return bots


@pytest.fixture
def client(settings: Settings, knowledge_base: FakeKnowledgeBase) -> Iterator[TestClient]:
    with TestClient(build_app(settings, knowledge_base), base_url=FRONTEND_BASE) as client:
        yield client


def build_app(
    settings: Settings, knowledge_base: FakeKnowledgeBase | None = None, **services: Any
) -> FastAPI:
    """The app with every vendor beyond Recall and OpenRouter's language models faked: Clerk,
    the Knowledge Base, the decision models (no Claim gets past them, no question or answer is
    declined, nothing is flagged as injected), web search, Bulbul, Sarvam's transliteration,
    and the Artifact writer and its file store."""
    defaults: dict[str, Any] = {
        "authenticator": TokenIsIdentity(),
        "knowledge_base": knowledge_base or FakeKnowledgeBase(),
        "decision_models": (FixedDecisions(p=0.0), FixedDecisions(), FixedDecisions()),
        "moderation_model": FixedDecisions(p=0.0),
        "screen_model": FixedDecisions(p=0.0),
        "web": FakeWeb(),
        "tts": FakeBulbul(),
        "transliterator": FakeTransliterator(),
        "indexing_poll_interval_s": 0.05,
        "artifact_writer": FakeWriter(),
        "artifact_files": FakeArtifactFiles(),
    }
    return create_app(settings, Overrides(**(defaults | services)))


class TokenIsIdentity:
    """Stands in for Clerk: the session cookie is the identity itself, as `sign_in` writes it."""

    async def identify(self, connection: HTTPConnection) -> Identity | None:
        token = connection.cookies.get(SESSION_COOKIE)
        if token is None:
            return None
        return Identity(**json.loads(base64.urlsafe_b64decode(token)))

    async def still_exists(self, user_id: str) -> bool:
        return True


def sign_in(
    client: TestClient, email: str, name: str = "Asha Rao", *, user_id: str | None = None
) -> None:
    """Sign in as someone Clerk has verified, for apps built with `TokenIsIdentity`: the Clerk
    user `user_id`, or one of the email's own."""
    identity = json.dumps(
        {"user_id": user_id or f"user_{email.lower()}", "email": email, "name": name}
    ).encode()
    client.cookies.set(SESSION_COOKIE, base64.urlsafe_b64encode(identity).decode())


def sign_out(client: TestClient) -> None:
    client.cookies.delete(SESSION_COOKIE)


def wait_until_ready(client: TestClient, meeting_id: str) -> None:
    """Until every Material of the meeting is out of Indexing and screened, as the background
    followers see."""
    for _ in range(100):
        materials = client.get(f"/api/meetings/{meeting_id}/materials").json()
        if all(m["state"] != "indexing" and m["screened"] for m in materials):
            return
        time.sleep(0.02)
    raise AssertionError("Materials stayed Indexing")


def an_email() -> str:
    return f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com"


def join(client: TestClient, url: str = MEET, **body: Any) -> dict[str, Any]:
    """Join a meeting as whoever is signed in; the meeting as the app answers it."""
    response = client.post("/api/meetings", json={"url": url, **body})
    assert response.status_code == 201, response.text
    return response.json()


def owner_joins(client: TestClient, **body: Any) -> dict[str, Any]:
    """Join a meeting as a new Owner, Asha."""
    sign_in(client, an_email(), name="Asha")
    return join(client, **body)


def add_delegate(client: TestClient, meeting_id: str, email: str) -> httpx2.Response:
    return client.post(f"/api/meetings/{meeting_id}/delegates", json={"email": email})


def join_meeting(client: TestClient) -> tuple[UUID, str, dict[str, Any]]:
    """Join as a new Owner, with Recall faked only while the bot is sent; return the meeting
    id, the path Recall streams to, and the bot sent."""
    bots = FakeBots()
    sign_in(client, an_email())
    with recall_serving(bots, RECALL_BASE):
        meeting = join(client, "https://meet.google.com/a-b-c")
    _, bot = bots.last()
    return UUID(meeting["id"]), bots.ingest_path(), bot


def eventually[T](read: Callable[[], T], expected: T, timeout_s: float = 5.0) -> None:
    """Wait for `read` to return `expected`: ingest is processed while the test thread waits."""
    deadline = time.monotonic() + timeout_s
    while (actual := read()) != expected:
        assert time.monotonic() < deadline, actual
        time.sleep(0.02)


def spoken(client: TestClient, meeting_id: UUID) -> list[tuple[str, str]]:
    response = client.get(f"/api/meetings/{meeting_id}/transcript")
    assert response.status_code == 200, response.text
    return [(u["speaker"], u["text"]) for u in response.json()["utterances"]]


def open_live(
    client: TestClient, meeting_id: object, origin: str = FRONTEND_BASE
) -> AbstractContextManager[WebSocketTestSession]:
    """The frontend's live websocket, carrying the session cookie and origin as a browser would."""
    # TestClient's websockets go to its own host, so the cookie jar wouldn't send the cookie.
    cookie = "; ".join(f"{name}={value}" for name, value in client.cookies.items())
    return client.websocket_connect(
        f"/api/meetings/{meeting_id}/transcript/live",
        headers={"cookie": cookie, "origin": origin},
    )


def subscribed(frontend: WebSocketTestSession, *, voice: bool = True) -> None:
    """The live websocket's opening: `subscribed`, then (with voice on) the voice state."""
    assert frontend.receive_json() == {"type": "subscribed"}
    if voice:
        assert frontend.receive_json() == {"type": "voice", "state": "idle"}
