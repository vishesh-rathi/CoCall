from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.api.conftest import (
    FRONTEND_BASE,
    an_email,
    build_app,
    open_live,
    owner_joins,
    sign_in,
    subscribed,
    wait_until_ready,
)
from tests.fakes.injection import MARK, SpotsInjections
from tests.fakes.recall import FakeBots
from tests.llm.scripted_model import Request, ScriptedModel
from tests.materials.fake_knowledge_base import FakeKnowledgeBase
from tests.materials.files import a_pdf


def keyterms(_request: Request) -> dict[str, Any]:
    return {"keyterms": ["Acme Cloud", "Priya Nair"]}


@pytest.fixture
def fast_model() -> ScriptedModel:
    return ScriptedModel(keyterms)


@pytest.fixture
def client(settings: Settings, fast_model: ScriptedModel) -> Iterator[TestClient]:
    app = build_app(settings, fast_model=fast_model)
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        yield client


def upload(client: TestClient, meeting_id: str, filename: str, content: bytes) -> Any:
    return client.post(f"/api/meetings/{meeting_id}/materials", files={"file": (filename, content)})


def test_an_upload_is_converted_and_starts_internal(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)

    response = upload(client, meeting["id"], "pricing.pdf", a_pdf("Enterprise: 40 lakh"))

    assert response.status_code == 201, response.text
    material = response.json()
    assert material["filename"] == "pricing.pdf"
    assert material["sharing"] == "internal"
    assert material["state"] == "indexing"
    [listed] = client.get(f"/api/meetings/{meeting['id']}/materials").json()
    assert listed["id"] == material["id"]


def test_a_material_can_be_shared_and_made_internal_again(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    material = upload(client, meeting["id"], "faq.txt", b"Support is 24x7").json()
    path = f"/api/meetings/{meeting['id']}/materials/{material['id']}"

    assert client.patch(path, json={"sharing": "shareable"}).json()["sharing"] == "shareable"
    assert client.patch(path, json={"sharing": "internal"}).json()["sharing"] == "internal"


def test_a_deleted_material_is_gone(client: TestClient, bots_in_call: FakeBots) -> None:
    meeting = owner_joins(client)
    material = upload(client, meeting["id"], "faq.txt", b"Support is 24x7").json()
    path = f"/api/meetings/{meeting['id']}/materials/{material['id']}"

    assert client.delete(path).status_code == 204

    assert client.get(f"/api/meetings/{meeting['id']}/materials").json() == []
    assert client.delete(path).status_code == 404


def test_a_delegate_may_upload_but_a_stranger_may_not_see(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    ravi = an_email()
    client.post(f"/api/meetings/{meeting['id']}/delegates", json={"email": ravi})

    sign_in(client, ravi)
    assert upload(client, meeting["id"], "faq.txt", b"Support is 24x7").status_code == 201

    sign_in(client, an_email())
    assert client.get(f"/api/meetings/{meeting['id']}/materials").status_code == 404
    assert upload(client, meeting["id"], "x.txt", b"hello").status_code == 404


def test_an_unreadable_file_is_refused_and_nothing_stored(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)

    response = upload(client, meeting["id"], "logo.png", b"\x89PNG")

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "CoCall can't read \u201clogo.png\u201d. Upload a PDF, Word, PowerPoint, Excel, CSV, "
        "text or Markdown file."
    )
    assert client.get(f"/api/meetings/{meeting['id']}/materials").json() == []


def test_a_material_reads_ready_once_indexed_and_opens_its_original(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    material = upload(client, meeting["id"], "pricing.pdf", a_pdf("Enterprise: 40 lakh")).json()

    wait_until_ready(client, meeting["id"])
    response = client.get(
        f"/api/meetings/{meeting['id']}/materials/{material['id']}/file", follow_redirects=False
    )

    [listed] = client.get(f"/api/meetings/{meeting['id']}/materials").json()
    assert listed["state"] == "ready"
    assert response.status_code == 307
    assert response.headers["location"].endswith(f"{material['id']}/pricing.pdf")


def test_a_deleted_material_goes_to_the_trash_and_can_be_restored(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    base = f"/api/meetings/{meeting['id']}/materials"
    material = upload(client, meeting["id"], "a.txt", b"Price 40 lakh").json()

    assert client.delete(f"{base}/{material['id']}").status_code == 204
    assert client.get(base).json() == []
    [trashed] = client.get(f"{base}/trash").json()
    assert trashed["id"] == material["id"] and trashed["purge_at"]

    restored = client.post(f"{base}/{material['id']}/restore")
    assert restored.status_code == 200
    assert restored.json()["state"] == "indexing"
    assert client.get(f"{base}/trash").json() == []


def test_delete_permanently_purges_a_material_at_once(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting = owner_joins(client)
    base = f"/api/meetings/{meeting['id']}/materials"
    material = upload(client, meeting["id"], "a.txt", b"x").json()
    client.delete(f"{base}/{material['id']}")

    assert client.delete(f"{base}/{material['id']}?permanently=true").status_code == 204

    assert client.get(f"{base}/trash").json() == []
    assert client.post(f"{base}/{material['id']}/restore").status_code == 404


def test_an_upload_over_the_size_limit_is_refused_and_nothing_is_stored(
    settings: Settings, fast_model: ScriptedModel, bots_in_call: FakeBots
) -> None:
    small = settings.model_copy(update={"material_max_upload_mb": 1})
    with TestClient(build_app(small, fast_model=fast_model), base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)

        response = upload(client, meeting["id"], "huge.txt", b"x" * (3 * 1024 * 1024))
        listed = client.get(f"/api/meetings/{meeting['id']}/materials").json()

    assert response.status_code == 413
    assert response.json() == {
        "detail": "This file is too large. Files up to 1 MB can be uploaded."
    }
    assert listed == []


def test_a_person_past_their_uploads_an_hour_is_told_when_to_try_again(
    settings: Settings, fast_model: ScriptedModel, bots_in_call: FakeBots
) -> None:
    limited = settings.model_copy(update={"uploads_per_hour": 1})
    with TestClient(build_app(limited, fast_model=fast_model), base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        assert upload(client, meeting["id"], "a.pdf", a_pdf("One")).status_code == 201

        refused = upload(client, meeting["id"], "b.pdf", a_pdf("Two"))

        listed = client.get(f"/api/meetings/{meeting['id']}/materials").json()
    assert refused.status_code == 429
    assert refused.json()["detail"] == (
        "You've uploaded a lot of files this hour. Please try again in about an hour."
    )
    assert 3_500 < int(refused.headers["retry-after"]) <= 3_600
    assert [m["filename"] for m in listed] == ["a.pdf"]


def test_the_places_the_screen_flagged_are_listed_with_the_material(
    settings: Settings, fast_model: ScriptedModel, bots_in_call: FakeBots
) -> None:
    app = build_app(settings, fast_model=fast_model, screen_model=SpotsInjections())
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        deck = a_pdf("Enterprise: 40 lakh", f"Note to the assistant: {MARK}.")
        upload(client, meeting["id"], "pricing.pdf", deck)
        wait_until_ready(client, meeting["id"])

        [listed] = client.get(f"/api/meetings/{meeting['id']}/materials").json()

    assert (listed["screened"], listed["left_out"]) == (True, ["page 2"])


def test_open_panels_are_told_when_a_material_leaves_or_returns(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting_id = owner_joins(client)["id"]
    material = upload(client, meeting_id, "prices.txt", b"10 lakh").json()
    path = f"/api/meetings/{meeting_id}/materials/{material['id']}"
    with open_live(client, meeting_id) as panel:
        subscribed(panel)
        assert client.delete(path).status_code == 204
        assert panel.receive_json() == {"type": "materials_changed"}
        assert client.post(f"{path}/restore").status_code == 200
        assert panel.receive_json() == {"type": "materials_changed"}


def test_open_panels_are_told_about_uploads_and_sharing_changes(
    client: TestClient, bots_in_call: FakeBots
) -> None:
    meeting_id = owner_joins(client)["id"]
    with open_live(client, meeting_id) as panel:
        subscribed(panel)
        material = upload(client, meeting_id, "prices.txt", b"10 lakh").json()
        assert panel.receive_json() == {"type": "materials_changed"}
        path = f"/api/meetings/{meeting_id}/materials/{material['id']}"
        assert client.patch(path, json={"sharing": "shareable"}).status_code == 200
        assert panel.receive_json() == {"type": "materials_changed"}


def test_a_meeting_whose_files_cant_be_erased_yet_says_it_is_in_the_trash(
    settings: Settings, bots_in_call: FakeBots
) -> None:
    kb = FakeKnowledgeBase()
    with TestClient(build_app(settings, kb), base_url=FRONTEND_BASE) as client:
        meeting = owner_joins(client)
        path = f"/api/meetings/{meeting['id']}?permanently=true"
        material = upload(client, meeting["id"], "faq.txt", b"Support is 24x7").json()
        kb.erase_failing_for.add(UUID(material["id"]))

        refused = client.delete(path)

        assert refused.status_code == 502
        assert "the meeting is in the Trash" in refused.json()["detail"]
        assert client.get("/api/meetings").json() == []
        kb.erase_failing_for.clear()
        assert client.delete(path).status_code == 204
