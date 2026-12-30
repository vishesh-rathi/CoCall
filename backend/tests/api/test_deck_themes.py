"""Deck Themes from the Panel: the Presets and one's own uploads listed, uploaded, removed, and
chosen with a Deck's request (ADR 0022)."""

import time
from collections.abc import Iterator
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.artifacts import MAX_THEME_BYTES
from app.core.config import Settings
from tests.api.conftest import FRONTEND_BASE, an_email, build_app, owner_joins, sign_in
from tests.artifacts.fakes import FakeArtifactFiles, FakeWriter
from tests.artifacts.templates import template
from tests.fakes.recall import FakeBots

DECK: dict[str, Any] = {
    "kind": "deck",
    "request": "A proposal deck for Acme's leadership",
    "length": "standard",
    "sources": ["transcript", "shareable"],
}


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = build_app(settings, artifact_writer=FakeWriter(), artifact_files=FakeArtifactFiles())
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        sign_in(client, an_email())
        yield client


def themes(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/deck-themes")
    assert response.status_code == 200, response.text
    return response.json()


def upload(
    client: TestClient, filename: str = "Acme brand.pptx", content: bytes | None = None
) -> httpx2.Response:
    return client.post(
        "/api/deck-themes", files={"file": (filename, content or template(slides=2))}
    )


def test_the_presets_are_listed_default_first_with_their_colours_and_fonts(
    client: TestClient,
) -> None:
    listed = themes(client)

    first = listed["presets"][0]
    assert [p["key"] for p in listed["presets"]] == [
        "boardroom", "carbon", "nord", "dawn", "solarized", "latte", "mocha", "dracula",
    ]  # fmt: skip
    assert first["name"] == "Boardroom"
    assert first["look"]["cover"] == "#1F3A5F"
    assert first["look"]["heading_font"] == "Calibri"
    assert listed["uploaded"] == []


def test_an_uploaded_theme_is_kept_for_its_uploader_with_its_picture(
    client: TestClient,
) -> None:
    response = upload(client)

    assert response.status_code == 201, response.text
    kept = response.json()
    assert (kept["name"], kept["uploaded"]) == ("Acme brand", True)
    assert kept["thumbnail"].startswith("data:image/jpeg;base64,")
    assert themes(client)["uploaded"] == [kept]

    sign_in(client, an_email())
    assert themes(client)["uploaded"] == []


@pytest.mark.parametrize(
    ("filename", "content", "status", "refusal"),
    [
        ("brand.key", b"keynote", 422, "Upload a PowerPoint deck or template"),
        ("brand.pptx", b"PK" + b"x" * MAX_THEME_BYTES, 413, "too large"),
    ],
)
def test_a_file_that_cant_be_a_theme_is_refused_saying_why(
    client: TestClient, filename: str, content: bytes, status: int, refusal: str
) -> None:
    response = upload(client, filename, content)

    assert response.status_code == status
    assert refusal in response.json()["detail"]


def test_a_removed_theme_leaves_the_list(client: TestClient) -> None:
    kept = upload(client).json()

    removed = client.delete(f"/api/deck-themes/{kept['key']}")
    again = client.delete(f"/api/deck-themes/{kept['key']}")

    assert removed.status_code == 204
    assert again.status_code == 404
    assert themes(client)["uploaded"] == []


def test_a_deck_is_requested_in_the_theme_chosen(client: TestClient, bots: FakeBots) -> None:
    meeting = owner_joins(client)
    kept = upload(client).json()
    post = f"/api/meetings/{meeting['id']}/artifacts"

    in_preset = client.post(post, json=DECK | {"theme": "dawn"})
    assert in_preset.status_code == 201, in_preset.text
    assert in_preset.json()["theme"] == {"key": "dawn", "name": "Dawn"}

    _finish(client, meeting["id"])
    in_upload = client.post(post, json=DECK | {"theme": kept["key"]})
    assert in_upload.status_code == 201, in_upload.text
    assert in_upload.json()["theme"] == {"key": kept["key"], "name": "Acme brand"}


def test_a_deck_without_a_theme_is_in_the_default_and_other_kinds_have_none(
    client: TestClient, bots: FakeBots
) -> None:
    meeting = owner_joins(client)
    post = f"/api/meetings/{meeting['id']}/artifacts"

    deck = client.post(post, json=DECK)
    _finish(client, meeting["id"])
    document = client.post(post, json=DECK | {"kind": "document", "theme": "dawn"})

    assert deck.json()["theme"] == {"key": "boardroom", "name": "Boardroom"}
    assert document.json()["theme"] is None


def test_a_theme_that_isnt_the_requesters_is_refused(client: TestClient, bots: FakeBots) -> None:
    kept = upload(client).json()
    sign_in(client, an_email())
    meeting = owner_joins(client)

    response = client.post(
        f"/api/meetings/{meeting['id']}/artifacts", json=DECK | {"theme": kept["key"]}
    )

    assert response.status_code == 422
    assert "isn't available any more" in response.json()["detail"]


def _finish(client: TestClient, meeting_id: str) -> None:
    """Waits for the meeting's Artifact to be written: one is written at a time."""
    deadline = time.monotonic() + 5
    while True:
        listed = client.get(f"/api/meetings/{meeting_id}/artifacts").json()
        if listed[0]["versions"][0]["status"] not in {"queued", "writing"}:
            return
        assert time.monotonic() < deadline
        time.sleep(0.02)
