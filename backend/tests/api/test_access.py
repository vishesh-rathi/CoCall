"""Every route under `/meetings/{meeting_id}` refuses anyone but the Owner and Delegates, and
the Owner-only ones refuse Delegates too (ADR 0002).

Walks the app's own routes, so a route added later without the access check fails here.
"""

import re
from collections.abc import Iterator
from typing import Any, cast
from uuid import uuid4

import httpx
import httpx2
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.errors import MEETING_NOT_FOUND
from app.core.config import Settings
from tests.api.conftest import (
    FRONTEND_BASE,
    RECALL_BASE,
    add_delegate,
    an_email,
    build_app,
    owner_joins,
    sign_in,
    sign_out,
)
from tests.fakes.recall import FakeBots
from tests.llm.scripted_model import ScriptedModel, failing

type Route = tuple[str, str, str | None]
"""Method, path and the request body's content type, if it takes one."""

VALID_JSON = {
    "email": "x@example.com",
    "question": "Price?",
    "sharing": "shareable",
    "web_checks": False,
    "on": False,
    "kind": "document",
    "request": "A follow-up recap",
    "length": "short",
    "sources": ["transcript"],
}
"""One body every meeting route with a JSON body accepts (each ignores the fields it lacks)."""


OWNER_ONLY: set[tuple[str, str]] = {
    ("PATCH", "/api/meetings/{meeting_id}"),
    ("DELETE", "/api/meetings/{meeting_id}"),
    ("POST", "/api/meetings/{meeting_id}/delegates"),
    ("DELETE", "/api/meetings/{meeting_id}/delegates/{email}"),
}
"""The routes only the meeting's Owner may use: a Delegate sees the meeting but never manages it."""


def meeting_routes(client: TestClient) -> list[Route]:
    """Every HTTP route under a meeting, from the app's own OpenAPI schema."""
    paths: dict[str, dict[str, dict[str, Any]]] = cast(FastAPI, client.app).openapi()["paths"]
    return sorted(
        (
            method.upper(),
            path,
            next(iter(operation.get("requestBody", {}).get("content", {})), None),
        )
        for path, operations in paths.items()
        if "{meeting_id}" in path
        for method, operation in operations.items()
    )


def call(client: TestClient, route: Route, meeting_id: str) -> httpx2.Response:
    """The route, with a valid body if it takes one, so only the access check can refuse it."""
    method, path, body = route
    url = concrete(path, meeting_id)
    if body == "multipart/form-data":
        return client.request(method, url, files={"file": ("notes.txt", b"Price 40 lakh")})
    if body == "application/json":
        return client.request(method, url, json=VALID_JSON)
    return client.request(method, url)


def concrete(path: str, meeting_id: str) -> str:
    """The path with the meeting filled in and any other parameter given a placeholder."""
    path = path.replace("{meeting_id}", meeting_id)
    return re.sub(
        r"\{(\w+)\}", lambda m: "x@example.com" if m[1] == "email" else str(uuid4()), path
    )


@pytest.fixture
def meeting_id(client: TestClient) -> Iterator[str]:
    sign_in(client, f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com")
    with respx.mock(base_url=RECALL_BASE) as recall:
        recall.post("/bot/").mock(
            return_value=httpx.Response(201, json={"id": str(uuid4()), "status_changes": []})
        )
        response = client.post("/api/meetings", json={"url": "https://meet.google.com/a-b-c"})
    assert response.status_code == 201, response.text
    yield response.json()["id"]


def test_there_are_meeting_routes_to_check(client: TestClient) -> None:
    assert len(meeting_routes(client)) >= 12


def test_every_meeting_route_needs_someone_signed_in(client: TestClient, meeting_id: str) -> None:
    sign_out(client)
    for route in meeting_routes(client):
        response = call(client, route, meeting_id)
        assert response.status_code == 401, (route, response.status_code)


def test_every_meeting_route_hides_the_meeting_from_a_stranger(
    client: TestClient, meeting_id: str
) -> None:
    sign_in(client, f"stranger-{uuid4().hex[:8]}@{uuid4().hex[:8]}.example.com")
    for route in meeting_routes(client):
        response = call(client, route, meeting_id)
        assert response.status_code == 404, (route, response.status_code)
        assert response.json() == {"detail": MEETING_NOT_FOUND}, route


def test_every_meeting_route_answers_a_missing_meeting_as_for_a_stranger(
    client: TestClient, meeting_id: str
) -> None:
    for route in meeting_routes(client):
        response = call(client, route, str(uuid4()))
        assert response.status_code == 404, (route, response.status_code)


@pytest.fixture
def delegated(settings: Settings, bots: FakeBots) -> Iterator[tuple[TestClient, str, str]]:
    """An app whose models fail rather than answer, and a meeting its Owner shared with a
    Delegate, who is signed in: the client, the meeting id and the Delegate's email."""
    model = ScriptedModel(failing)
    app = build_app(settings, model=model, fast_model=model)
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        delegate = an_email()
        assert add_delegate(client, meeting["id"], delegate).status_code == 200
        sign_in(client, delegate, name="Ravi")
        yield client, meeting["id"], delegate


def test_the_owner_only_routes_are_meeting_routes(client: TestClient) -> None:
    assert {(method, path) for method, path, _ in meeting_routes(client)} >= OWNER_ONLY


@pytest.mark.parametrize(("method", "path"), sorted(OWNER_ONLY))
def test_every_owner_only_route_refuses_a_delegate(
    delegated: tuple[TestClient, str, str], method: str, path: str
) -> None:
    client, meeting_id, delegate = delegated
    [route] = [r for r in meeting_routes(client) if r[:2] == (method, path)]

    response = call(client, route, meeting_id)

    assert response.status_code == 403, response.text
    after = client.get(f"/api/meetings/{meeting_id}").json()
    assert (after["delegates"], after["web_checks"]) == ([delegate], True)


def test_every_other_meeting_route_lets_a_delegate_in(
    delegated: tuple[TestClient, str, str],
) -> None:
    """Completes the table above: a route refusing Delegates that isn't in it fails here."""
    client, meeting_id, _ = delegated
    for route in meeting_routes(client):
        if route[:2] in OWNER_ONLY:
            continue
        response = call(client, route, meeting_id)
        assert response.status_code not in (401, 403), (route, response.status_code)
        assert response.status_code != 404 or response.json() != {"detail": MEETING_NOT_FOUND}, (
            route
        )
