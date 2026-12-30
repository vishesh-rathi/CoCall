"""Artifacts requested from the Panel: queued, written in the background, shared with the Owner
and Delegates, limited per meeting and per person, and failed rather than left hanging
(ADR 0019, ticket 38)."""

import time
from collections.abc import Iterator
from io import BytesIO
from typing import Any
from uuid import UUID

import httpx2
import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from app.artifacts import MAX_OUTLINE_BYTES, MAX_OUTLINE_CHARS, ArtifactLimits
from app.artifacts.service import COULD_NOT_WRITE, INTERRUPTED, TOOK_TOO_LONG
from app.core.config import Settings
from tests.api.conftest import (
    FRONTEND_BASE,
    add_delegate,
    an_email,
    build_app,
    make_settings,
    open_live,
    owner_joins,
    sign_in,
    subscribed,
    wait_until_ready,
)
from tests.artifacts.decks import texts
from tests.artifacts.fakes import FakeArtifactFiles, FakeWriter
from tests.artifacts.templates import template
from tests.fakes.recall import FakeBots
from tests.llm.scripted_model import Request, ScriptedModel

RECAP: dict[str, Any] = {
    "kind": "document",
    "request": "A follow-up recap with the pricing we agreed",
    "length": "standard",
    "sources": ["transcript", "shareable"],
}


@pytest.fixture
def writer() -> FakeWriter:
    return FakeWriter()


@pytest.fixture
def files() -> FakeArtifactFiles:
    return FakeArtifactFiles()


@pytest.fixture
def client(
    settings: Settings, writer: FakeWriter, files: FakeArtifactFiles
) -> Iterator[TestClient]:
    app = build_app(settings, artifact_writer=writer, artifact_files=files)
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        yield client


def request(client: TestClient, meeting_id: str, **changes: Any) -> httpx2.Response:
    return client.post(f"/api/meetings/{meeting_id}/artifacts", json=RECAP | changes)


def artifacts(client: TestClient, meeting_id: str) -> list[dict[str, Any]]:
    response = client.get(f"/api/meetings/{meeting_id}/artifacts")
    assert response.status_code == 200, response.text
    return response.json()


def latest_status(client: TestClient, meeting_id: str) -> str:
    return artifacts(client, meeting_id)[0]["versions"][0]["status"]


def until_finished(client: TestClient, meeting_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while (version := artifacts(client, meeting_id)[0]["versions"][0])["status"] in {
        "queued",
        "writing",
    }:
        assert time.monotonic() < deadline, version
        time.sleep(0.02)
    return version


def test_an_owner_requests_a_document_and_downloads_it_once_ready(
    client: TestClient, bots: FakeBots, writer: FakeWriter, files: FakeArtifactFiles
) -> None:
    meeting = owner_joins(client)

    response = request(client, meeting["id"])

    assert response.status_code == 201, response.text
    queued = response.json()
    assert queued["kind"] == "document"
    assert queued["request"] == RECAP["request"]
    assert queued["length"] == "standard"
    assert queued["sources"] == ["shareable", "transcript"]
    assert queued["requested_by"] == "Asha"
    assert [v["number"] for v in queued["versions"]] == [1]
    assert queued["versions"][0]["status"] == "queued"

    ready = until_finished(client, meeting["id"])
    assert ready["status"] == "ready"
    assert ready["title"] == "Follow-up"
    assert ready["unsupported_figures"] == 2
    assert ready["finished_at"] is not None
    assert writer.written[0].request.request == RECAP["request"]
    assert files.stored[writer.written[0].id, 1] == b"docx bytes"

    download = client.get(
        f"/api/meetings/{meeting['id']}/artifacts/{queued['id']}/versions/1/file",
        follow_redirects=False,
    )
    assert download.status_code == 307
    assert download.headers["location"].endswith(f"/{queued['id']}/1/call-follow-up.docx")


def test_a_delegates_artifacts_are_shared_with_the_owner(
    client: TestClient, bots: FakeBots
) -> None:
    meeting = owner_joins(client)
    delegate = an_email()
    add_delegate(client, meeting["id"], delegate)

    sign_in(client, delegate, name="Ravi")
    assert request(client, meeting["id"]).status_code == 201
    until_finished(client, meeting["id"])

    sign_in(client, an_email(), name="Asha")
    stranger = client.get(f"/api/meetings/{meeting['id']}/artifacts")
    assert stranger.status_code == 404


def test_a_second_request_waits_for_the_first_in_the_same_meeting(
    client: TestClient, bots: FakeBots, writer: FakeWriter
) -> None:
    meeting = owner_joins(client)
    writer.hold()
    assert request(client, meeting["id"]).status_code == 201

    second = request(client, meeting["id"])

    assert second.status_code == 409
    assert second.json()["detail"] == (
        "CoCall is already writing one for this meeting. Please wait for it to finish."
    )
    writer.release()
    until_finished(client, meeting["id"])
    assert request(client, meeting["id"]).status_code == 201


def test_a_person_is_limited_per_hour_across_meetings(database_url: str, bots: FakeBots) -> None:
    settings = make_settings(database_url, artifacts_per_hour=2)
    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as client:
        first = owner_joins(client)
        assert request(client, first["id"]).status_code == 201
        until_finished(client, first["id"])
        assert request(client, first["id"]).status_code == 201
        until_finished(client, first["id"])
        second = client.post("/api/meetings", json={"url": "https://meet.google.com/x-y-z"})

        refused = request(client, second.json()["id"])

    assert refused.status_code == 429
    assert "try again in" in refused.json()["detail"]
    assert int(refused.headers["Retry-After"]) > 0


OUTLINE: dict[str, str] = {"filename": "outline.md", "text": "1. Today\n2. Pricing"}


def test_a_deck_asks_for_a_length_unless_it_has_an_outline(
    client: TestClient, bots: FakeBots
) -> None:
    meeting = owner_joins(client)

    without = request(client, meeting["id"], kind="deck", length=None)
    outlined = request(client, meeting["id"], kind="deck", length=None, outline=OUTLINE)

    assert without.status_code == 422
    assert outlined.status_code == 201, outlined.text
    assert outlined.json()["kind"] == "deck"
    assert outlined.json()["outline"] == "outline.md"


def test_only_a_deck_keeps_an_outline(client: TestClient, bots: FakeBots) -> None:
    meeting = owner_joins(client)

    response = request(client, meeting["id"], outline=OUTLINE)

    assert response.status_code == 201, response.text
    assert response.json()["outline"] is None


def test_an_outline_longer_than_an_outline_may_be_is_refused(
    client: TestClient, bots: FakeBots
) -> None:
    meeting = owner_joins(client)
    long = OUTLINE | {"text": "x" * (MAX_OUTLINE_CHARS + 1)}

    response = request(client, meeting["id"], kind="deck", outline=long)

    assert response.status_code == 422
    assert artifacts(client, meeting["id"]) == []


def test_an_uploaded_outline_is_read_and_sent_back(client: TestClient, bots: FakeBots) -> None:
    meeting = owner_joins(client)

    response = client.post(
        f"/api/meetings/{meeting['id']}/artifacts/outlines",
        files={"file": ("plan.md", b"# Deck\n1. Today\n2. Pricing\n")},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"filename": "plan.md", "text": "# Deck\n1. Today\n2. Pricing"}


@pytest.mark.parametrize(
    ("filename", "content", "refusal"),
    [
        ("plan.xlsx", b"PK", "can't read “plan.xlsx” as an Outline"),
        ("plan.txt", b"   \n", "is empty"),
        ("plan.txt", b"x" * (MAX_OUTLINE_CHARS + 1), "too long for an Outline"),
    ],
)
def test_an_upload_that_cant_be_an_outline_is_refused_saying_why(
    client: TestClient, bots: FakeBots, filename: str, content: bytes, refusal: str
) -> None:
    meeting = owner_joins(client)

    response = client.post(
        f"/api/meetings/{meeting['id']}/artifacts/outlines", files={"file": (filename, content)}
    )

    assert response.status_code == 422
    assert refusal in response.json()["detail"]


def test_an_outline_past_its_size_is_refused_before_it_is_read(
    client: TestClient, bots: FakeBots
) -> None:
    meeting = owner_joins(client)

    response = client.post(
        f"/api/meetings/{meeting['id']}/artifacts/outlines",
        files={"file": ("plan.txt", b"x" * (MAX_OUTLINE_BYTES + 1))},
    )

    assert response.status_code == 413


def test_a_person_reads_only_so_many_outlines_an_hour(settings: Settings, bots: FakeBots) -> None:
    app = build_app(settings, artifact_limits=ArtifactLimits(outlines_per_hour=1))
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        path = f"/api/meetings/{owner_joins(client)['id']}/artifacts/outlines"
        read = client.post(path, files={"file": ("plan.txt", b"1. Today")})
        refused = client.post(path, files={"file": ("plan.txt", b"1. Today")})

    assert read.status_code == 200
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 0


def test_only_the_meetings_people_may_read_an_outline(client: TestClient, bots: FakeBots) -> None:
    meeting = owner_joins(client)
    sign_in(client, an_email())

    response = client.post(
        f"/api/meetings/{meeting['id']}/artifacts/outlines",
        files={"file": ("plan.md", b"1. Today")},
    )

    assert response.status_code == 404


PLANS: dict[str, Any] = {
    "kind": "spreadsheet",
    "request": "Compare the plans we discussed",
    "sources": ["shareable"],
    "columns": [
        {"name": "Plan", "type": "text", "description": "The plan's name"},
        {"name": "Seats", "type": "number", "description": "Seats quoted"},
        {"name": "Price", "type": "currency", "description": "Monthly price per seat"},
        {"name": "Total", "type": "currency", "description": "Seats times price"},
        {
            "name": "Tier",
            "type": "enum",
            "description": "Deal size",
            "options": ["Small", "Large"],
        },
    ],
}


def test_a_spreadsheet_keeps_its_columns(client: TestClient, bots: FakeBots) -> None:
    meeting = owner_joins(client)

    response = client.post(f"/api/meetings/{meeting['id']}/artifacts", json=PLANS)

    assert response.status_code == 201, response.text
    assert response.json()["columns"] == [
        {"options": [], **column} if "options" not in column else column
        for column in PLANS["columns"]
    ]
    assert artifacts(client, meeting["id"])[0]["columns"][4]["options"] == ["Small", "Large"]


def test_a_spreadsheet_takes_as_many_columns_as_asked_for(
    client: TestClient, bots: FakeBots
) -> None:
    meeting = owner_joins(client)
    columns = [{"name": f"C{n}", "type": "text", "description": "x"} for n in range(60)]

    response = client.post(
        f"/api/meetings/{meeting['id']}/artifacts", json=PLANS | {"columns": columns}
    )

    assert response.status_code == 201, response.text
    assert len(response.json()["columns"]) == 60


def test_a_spreadsheet_has_no_length_and_ignores_one_sent(
    client: TestClient, bots: FakeBots
) -> None:
    meeting = owner_joins(client)

    sent = client.post(
        f"/api/meetings/{meeting['id']}/artifacts", json=PLANS | {"length": "detailed"}
    )

    assert sent.status_code == 201, sent.text
    assert sent.json()["length"] == "standard"


def test_a_document_without_a_length_is_refused(client: TestClient, bots: FakeBots) -> None:
    meeting = owner_joins(client)
    body = {"kind": "document", "request": "A recap", "sources": ["transcript"]}

    response = client.post(f"/api/meetings/{meeting['id']}/artifacts", json=body)

    assert response.status_code == 422


def test_a_documents_columns_are_ignored(client: TestClient, bots: FakeBots) -> None:
    meeting = owner_joins(client)

    response = request(client, meeting["id"], columns=PLANS["columns"])

    assert response.json()["columns"] == []


@pytest.mark.parametrize(
    "columns",
    [
        [],
        [{"name": "Plan", "type": "text", "description": ""}],
        [{"name": "Plan [a]", "type": "text", "description": "x"}],
        [
            {"name": "Plan", "type": "text", "description": "x"},
            {"name": "plan", "type": "number", "description": "y"},
        ],
        [{"name": "Tier", "type": "enum", "description": "x", "options": ["Only"]}],
        [{"name": "Tier", "type": "enum", "description": "x", "options": ["A", "a"]}],
    ],
)
def test_a_spreadsheet_with_missing_or_unclear_columns_is_refused(
    client: TestClient, bots: FakeBots, columns: list[dict[str, Any]]
) -> None:
    meeting = owner_joins(client)

    response = client.post(
        f"/api/meetings/{meeting['id']}/artifacts", json=PLANS | {"columns": columns}
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"request": "  "},
        {"request": "x" * 501},
        {"sources": []},
        {"length": "epic"},
        {"sources": ["corrections"]},
    ],
)
def test_an_incomplete_request_is_refused(
    client: TestClient, bots: FakeBots, changes: dict[str, Any]
) -> None:
    meeting = owner_joins(client)

    assert request(client, meeting["id"], **changes).status_code == 422


def test_a_writer_that_fails_leaves_a_failed_version_and_no_file(
    client: TestClient, bots: FakeBots, writer: FakeWriter
) -> None:
    meeting = owner_joins(client)
    writer.failing = True
    artifact = request(client, meeting["id"]).json()

    failed = until_finished(client, meeting["id"])

    assert failed["status"] == "failed"
    assert failed["failure"] == COULD_NOT_WRITE
    download = client.get(
        f"/api/meetings/{meeting['id']}/artifacts/{artifact['id']}/versions/1/file",
        follow_redirects=False,
    )
    assert download.status_code == 404


def test_a_file_store_that_fails_fails_the_version(
    client: TestClient, bots: FakeBots, files: FakeArtifactFiles
) -> None:
    meeting = owner_joins(client)
    files.failing = True
    request(client, meeting["id"])

    assert until_finished(client, meeting["id"])["failure"] == COULD_NOT_WRITE


def test_a_write_past_its_time_limit_fails(database_url: str, bots: FakeBots) -> None:
    app = build_app(
        make_settings(database_url),
        artifact_writer=FakeWriter(hangs=True),
        artifact_limits=ArtifactLimits(write_timeout_s=0.2),
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        request(client, meeting["id"])

        failed = until_finished(client, meeting["id"])

        assert failed["failure"] == TOOK_TOO_LONG
        assert request(client, meeting["id"]).status_code == 201


def test_a_restart_fails_what_was_being_written(database_url: str, bots: FakeBots) -> None:
    settings = make_settings(database_url)
    with TestClient(
        build_app(settings, artifact_writer=FakeWriter(hangs=True)), base_url=FRONTEND_BASE
    ) as before:
        meeting = owner_joins(before)
        request(before, meeting["id"])
        until_writing = time.monotonic() + 5
        while latest_status(before, meeting["id"]) != "writing":
            assert time.monotonic() < until_writing
            time.sleep(0.02)
        cookies = dict(before.cookies)

    with TestClient(build_app(settings), base_url=FRONTEND_BASE, cookies=cookies) as after:
        version = artifacts(after, meeting["id"])[0]["versions"][0]

    assert version["status"] == "failed"
    assert version["failure"] == INTERRUPTED


def test_the_panel_sees_each_status_change_live(
    client: TestClient, bots: FakeBots, writer: FakeWriter
) -> None:
    meeting = owner_joins(client)
    with open_live(client, meeting["id"]) as frontend:
        subscribed(frontend)

        request(client, meeting["id"])

        statuses = [frontend.receive_json() for _ in range(3)]
        path = f"/api/meetings/{meeting['id']}/artifacts/{statuses[-1]['artifact']['id']}"
        assert client.delete(path).status_code == 204
        assert frontend.receive_json() == {"type": "artifacts_changed"}
        assert client.post(f"{path}/restore").status_code == 200
        assert frontend.receive_json() == {"type": "artifacts_changed"}

    assert {message["type"] for message in statuses} == {"artifact"}
    assert [m["artifact"]["versions"][0]["status"] for m in statuses] == [
        "queued",
        "writing",
        "ready",
    ]
    assert statuses[-1]["artifact"]["versions"][0]["title"] == "Follow-up"


def drafting(request: Request) -> dict[str, Any]:
    if "keyterms" in request.schema.model_fields:
        return {"keyterms": []}
    return {
        "title": "Follow-up for Acme",
        "subtitle": "",
        "blocks": [
            {"kind": "heading", "text": "Pricing", "items": [], "rows": [], "sources": []},
            {
                "kind": "paragraph",
                "text": "Enterprise is ₹40 lakh with a 15% uplift.",
                "items": [],
                "rows": [],
                "sources": ["P1"],
            },
        ],
    }


def test_the_document_writer_drafts_flags_and_lays_out_the_file(
    database_url: str, bots: FakeBots
) -> None:
    files = FakeArtifactFiles()
    model = ScriptedModel(drafting)
    app = build_app(
        make_settings(database_url),
        fast_model=model,
        artifact_model=model,
        artifact_writer=None,
        artifact_files=files,
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        material = client.post(
            f"/api/meetings/{meeting['id']}/materials",
            files={"file": ("pricing.txt", b"Enterprise: 40 lakh")},
        ).json()
        client.patch(
            f"/api/meetings/{meeting['id']}/materials/{material['id']}",
            json={"sharing": "shareable"},
        )
        wait_until_ready(client, meeting["id"])

        artifact = request(client, meeting["id"], sources=["shareable"]).json()
        ready = until_finished(client, meeting["id"])

    assert ready["status"] == "ready", ready
    assert ready["title"] == "Follow-up for Acme"
    assert ready["unsupported_figures"] == 1
    document = Document(BytesIO(files.stored[UUID(artifact["id"]), 1]))
    text = "\n".join(p.text for p in document.paragraphs)
    assert "Follow-up for Acme" in text
    assert "Enterprise is ₹40 lakh with a 15% ⚠ uplift." in text
    assert "⚠ Not found in the call or Materials: 15%" in text
    assert "It can be wrong" in text
    assert "Google Meet call · Prepared by CoCall for Asha" in text
    assert "pricing.txt" in text.split("Sources")[-1]


def building(request: Request) -> dict[str, Any]:
    if "keyterms" in request.schema.model_fields:
        return {"keyterms": []}
    return {
        "title": "Plan Comparison: Acme",
        "subtitle": "",
        "rows_are": "One plan quoted",
        "columns": {
            "c1": {"formula": "", "total": "none"},
            "c2": {"formula": "", "total": "sum"},
            "c3": {"formula": "", "total": "none"},
            "c4": {"formula": "=[Seats]*[Price]", "total": "sum"},
            "c5": {"formula": "", "total": "none"},
        },
        "rows": [{"c1": "Enterprise", "c2": "20", "c3": "₹40 lakh", "c4": "", "c5": "Large"}],
        "notes": [],
        "sources": ["P1"],
    }


def test_the_spreadsheet_writer_builds_and_lays_out_the_workbook(
    database_url: str, bots: FakeBots
) -> None:
    files = FakeArtifactFiles()
    model = ScriptedModel(building)
    app = build_app(
        make_settings(database_url),
        fast_model=model,
        artifact_model=model,
        artifact_writer=None,
        artifact_files=files,
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        material = client.post(
            f"/api/meetings/{meeting['id']}/materials",
            files={"file": ("pricing.txt", b"Enterprise: 40 lakh")},
        ).json()
        client.patch(
            f"/api/meetings/{meeting['id']}/materials/{material['id']}",
            json={"sharing": "shareable"},
        )
        wait_until_ready(client, meeting["id"])

        artifact = client.post(f"/api/meetings/{meeting['id']}/artifacts", json=PLANS).json()
        ready = until_finished(client, meeting["id"])
        download = client.get(
            f"/api/meetings/{meeting['id']}/artifacts/{artifact['id']}/versions/1/file",
            follow_redirects=False,
        )

    assert ready["status"] == "ready", ready
    assert ready["unsupported_figures"] == 1  # 20 seats: said nowhere.
    assert download.headers["location"].endswith(".xlsx")
    book = load_workbook(BytesIO(files.stored[UUID(artifact["id"]), 1]))
    table = book.worksheets[0]
    assert [c.value for c in table[4]] == ["Plan", "Seats", "Price", "Total", "Tier"]
    assert table["D5"].value == "=B5*C5"
    assert table["C5"].value == 4_000_000
    assert "pricing.txt" in str([c.value for r in book["About"].iter_rows() for c in r])


def test_a_document_with_nothing_to_draw_on_fails_saying_so(
    database_url: str, bots: FakeBots
) -> None:
    model = ScriptedModel(drafting)
    app = build_app(make_settings(database_url), artifact_model=model, artifact_writer=None)
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        request(client, meeting["id"], sources=["transcript"])

        failed = until_finished(client, meeting["id"])

    assert failed["status"] == "failed"
    assert failed["failure"].startswith("There's nothing to write from yet")
    assert model.requests == []


def presenting(request: Request) -> dict[str, Any]:
    if "keyterms" in request.schema.model_fields:
        return {"keyterms": []}
    figures = [
        {"value": "₹40 lakh", "label": "Enterprise"},
        {"value": "₹45 lakh", "label": "Renewal"},
    ]
    return {
        "title": "Fleet Proposal for Acme",
        "subtitle": "",
        "outline_slides": 2,
        "slides": [
            {
                "layout": "key_figures",
                "title": "The Deal in Numbers",
                "lead": "",
                "points": [],
                "columns": [],
                "figures": figures,
                "rows": [],
                "chart": "none",
                "quote": "",
                "speaker": "",
                "notes": "Walk through the price.",
                "covered": True,
                "sources": ["P1"],
            }
        ],
    }


def test_the_deck_writer_drafts_flags_and_lays_out_the_slides(
    database_url: str, bots: FakeBots
) -> None:
    files = FakeArtifactFiles()
    model = ScriptedModel(presenting)
    app = build_app(
        make_settings(database_url),
        fast_model=model,
        artifact_model=model,
        artifact_writer=None,
        artifact_files=files,
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        material = client.post(
            f"/api/meetings/{meeting['id']}/materials",
            files={"file": ("pricing.txt", b"Enterprise: 40 lakh")},
        ).json()
        client.patch(
            f"/api/meetings/{meeting['id']}/materials/{material['id']}",
            json={"sharing": "shareable"},
        )
        wait_until_ready(client, meeting["id"])

        artifact = request(
            client, meeting["id"], kind="deck", length=None, sources=["shareable"], outline=OUTLINE
        ).json()
        ready = until_finished(client, meeting["id"])
        download = client.get(
            f"/api/meetings/{meeting['id']}/artifacts/{artifact['id']}/versions/1/file",
            follow_redirects=False,
        )

    assert ready["status"] == "ready", ready
    assert ready["unsupported_figures"] == 1  # ₹45 lakh: in no source, nor in the Outline.
    assert download.headers["location"].endswith(".pptx")
    [writing] = [r for r in model.requests if "slides" in r.schema.model_fields]
    assert "<outline>\n1. Today\n2. Pricing\n</outline>" in writing.prompt
    deck = Presentation(BytesIO(files.stored[UUID(artifact["id"]), 1]))
    assert "The Deal in Numbers" in texts(deck.slides[1])
    assert "pricing.txt" in "\n".join(texts(deck.slides[len(deck.slides) - 1]))


def test_a_deck_is_laid_out_in_the_uploaded_theme_it_was_asked_for(
    database_url: str, bots: FakeBots
) -> None:
    files = FakeArtifactFiles()
    model = ScriptedModel(presenting)
    app = build_app(
        make_settings(database_url),
        fast_model=model,
        artifact_model=model,
        artifact_writer=None,
        artifact_files=files,
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        material = client.post(
            f"/api/meetings/{meeting['id']}/materials",
            files={"file": ("pricing.txt", b"Enterprise: 40 lakh")},
        ).json()
        client.patch(
            f"/api/meetings/{meeting['id']}/materials/{material['id']}",
            json={"sharing": "shareable"},
        )
        wait_until_ready(client, meeting["id"])
        brand = template(fonts=("Georgia", "Georgia"), colours={"accent1": "E4572E"}, slides=2)
        theme = client.post("/api/deck-themes", files={"file": ("Acme.pptx", brand)}).json()

        artifact = request(
            client, meeting["id"], kind="deck", sources=["shareable"], theme=theme["key"]
        ).json()
        ready = until_finished(client, meeting["id"])

    assert ready["status"] == "ready", ready
    deck = Presentation(BytesIO(files.stored[UUID(artifact["id"]), 1]))
    # Their cover layout, none of their own slides, and their fonts.
    assert deck.slides[0].slide_layout.name == "Title Slide"
    assert "Their slide 1" not in "\n".join(texts(deck.slides[0]))
    assert "Georgia" in deck.slide_master.part.part_related_by(RT.THEME).blob.decode()
