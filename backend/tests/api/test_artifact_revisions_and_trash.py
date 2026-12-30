"""Revisions as new, immutable Versions, and Artifacts in the Trash (ADR 0014, 0019; tickets 43
and 44)."""

from collections.abc import Iterator
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.artifacts import MAX_VERSIONS
from app.core.config import Settings
from tests.api.conftest import (
    FRONTEND_BASE,
    add_delegate,
    an_email,
    build_app,
    make_settings,
    owner_joins,
    sign_in,
    wait_until_ready,
)
from tests.api.test_artifacts import artifacts, drafting, request, until_finished
from tests.artifacts.fakes import FakeArtifactFiles, FakeWriter
from tests.fakes.recall import FakeBots
from tests.llm.scripted_model import ScriptedModel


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


def ready_artifact(client: TestClient) -> tuple[str, str]:
    meeting = owner_joins(client)
    artifact = request(client, meeting["id"]).json()
    until_finished(client, meeting["id"])
    return meeting["id"], artifact["id"]


def revise(
    client: TestClient, meeting_id: str, artifact_id: str, change: str = "Shorter"
) -> httpx2.Response:
    return client.post(
        f"/api/meetings/{meeting_id}/artifacts/{artifact_id}/revisions", json={"change": change}
    )


def download(client: TestClient, meeting_id: str, artifact_id: str, number: int) -> int:
    return client.get(
        f"/api/meetings/{meeting_id}/artifacts/{artifact_id}/versions/{number}/file",
        follow_redirects=False,
    ).status_code


# Revisions (ticket 43).


def test_a_revision_makes_version_2_without_touching_version_1(
    client: TestClient, bots: FakeBots, writer: FakeWriter, files: FakeArtifactFiles
) -> None:
    meeting_id, artifact_id = ready_artifact(client)
    first_file = files.stored[writer.written[0].id, 1]

    response = revise(client, meeting_id, artifact_id, "Add the 10% discount")

    assert response.status_code == 201, response.text
    queued = response.json()
    assert [v["number"] for v in queued["versions"]] == [2, 1]
    assert queued["versions"][0]["status"] == "queued"
    assert queued["versions"][0]["change"] == "Add the 10% discount"
    assert queued["revisable"] is False
    until_finished(client, meeting_id)
    [listed] = artifacts(client, meeting_id)
    assert [(v["number"], v["status"]) for v in listed["versions"]] == [
        (2, "ready"),
        (1, "ready"),
    ]
    assert listed["versions"][1]["change"] is None
    assert listed["revisable"] is True
    [_, revision] = writer.revisions
    assert revision is not None
    assert revision.change == "Add the 10% discount"
    assert revision.revises == 1
    assert files.stored[writer.written[0].id, 1] == first_file
    assert download(client, meeting_id, artifact_id, 1) == 307
    assert download(client, meeting_id, artifact_id, 2) == 307


def test_the_eleventh_version_is_refused(database_url: str, bots: FakeBots) -> None:
    settings = make_settings(database_url, artifacts_per_hour=MAX_VERSIONS + 5)
    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as client:
        meeting_id, artifact_id = ready_artifact(client)
        for _ in range(MAX_VERSIONS - 1):
            assert revise(client, meeting_id, artifact_id).status_code == 201
            until_finished(client, meeting_id)
        assert artifacts(client, meeting_id)[0]["revisable"] is False

        refused = revise(client, meeting_id, artifact_id)

    assert refused.status_code == 409
    assert f"has {MAX_VERSIONS} versions" in refused.json()["detail"]


def test_revisions_count_toward_the_hourly_limit(database_url: str, bots: FakeBots) -> None:
    settings = make_settings(database_url, artifacts_per_hour=2)
    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as client:
        meeting_id, artifact_id = ready_artifact(client)
        assert revise(client, meeting_id, artifact_id).status_code == 201
        until_finished(client, meeting_id)

        refused = revise(client, meeting_id, artifact_id)

    assert refused.status_code == 429


def test_a_revision_waits_for_anything_in_progress_in_the_meeting(
    client: TestClient, bots: FakeBots, writer: FakeWriter
) -> None:
    meeting_id, artifact_id = ready_artifact(client)
    writer.hold()
    assert request(client, meeting_id).status_code == 201

    refused = revise(client, meeting_id, artifact_id)

    writer.release()
    assert refused.status_code == 409
    until_finished(client, meeting_id)


def test_a_failed_revision_leaves_earlier_versions_downloadable(
    client: TestClient, bots: FakeBots, writer: FakeWriter
) -> None:
    meeting_id, artifact_id = ready_artifact(client)
    writer.failing = True

    assert revise(client, meeting_id, artifact_id).status_code == 201
    failed = until_finished(client, meeting_id)

    assert failed["number"] == 2
    assert failed["status"] == "failed"
    assert download(client, meeting_id, artifact_id, 1) == 307
    assert download(client, meeting_id, artifact_id, 2) == 404
    # A Revision after a failed one still starts from the last Ready Version.
    writer.failing = False
    assert revise(client, meeting_id, artifact_id).status_code == 201
    until_finished(client, meeting_id)
    assert writer.revisions[-1] is not None
    assert writer.revisions[-1].revises == 1


def test_a_failed_first_version_cannot_be_revised(
    client: TestClient, bots: FakeBots, writer: FakeWriter
) -> None:
    writer.failing = True
    meeting_id, artifact_id = ready_artifact(client)

    refused = revise(client, meeting_id, artifact_id)

    assert refused.status_code == 409
    assert "no finished version" in refused.json()["detail"]
    assert artifacts(client, meeting_id)[0]["revisable"] is False


@pytest.mark.parametrize("change", ["", "   ", "x" * 501])
def test_an_empty_or_overlong_change_is_refused(
    client: TestClient, bots: FakeBots, change: str
) -> None:
    meeting_id, artifact_id = ready_artifact(client)

    assert revise(client, meeting_id, artifact_id, change).status_code == 422


def test_a_delegate_may_revise_and_a_stranger_may_not(client: TestClient, bots: FakeBots) -> None:
    meeting_id, artifact_id = ready_artifact(client)
    delegate = an_email()
    add_delegate(client, meeting_id, delegate)

    sign_in(client, delegate, name="Ravi")
    assert revise(client, meeting_id, artifact_id).status_code == 201
    until_finished(client, meeting_id)

    sign_in(client, an_email(), name="Mallory")
    assert revise(client, meeting_id, artifact_id).status_code == 404


# The Trash (ticket 44).


def trash(client: TestClient, meeting_id: str, artifact_id: str, **params: Any) -> int:
    return client.delete(
        f"/api/meetings/{meeting_id}/artifacts/{artifact_id}", params=params
    ).status_code


def trashed(client: TestClient, meeting_id: str) -> list[dict[str, Any]]:
    response = client.get(f"/api/meetings/{meeting_id}/artifacts/trash")
    assert response.status_code == 200, response.text
    return response.json()


def test_an_artifact_in_the_trash_is_neither_listed_nor_downloadable_until_restored(
    client: TestClient, bots: FakeBots, files: FakeArtifactFiles
) -> None:
    meeting_id, artifact_id = ready_artifact(client)
    assert revise(client, meeting_id, artifact_id).status_code == 201
    until_finished(client, meeting_id)

    assert trash(client, meeting_id, artifact_id) == 204

    assert artifacts(client, meeting_id) == []
    [in_trash] = trashed(client, meeting_id)
    assert in_trash["id"] == artifact_id
    assert in_trash["purge_at"] is not None
    assert download(client, meeting_id, artifact_id, 1) == 404
    assert revise(client, meeting_id, artifact_id).status_code == 404
    assert len(files.stored) == 2  # Kept for a restore.

    restored = client.post(f"/api/meetings/{meeting_id}/artifacts/{artifact_id}/restore")

    assert restored.status_code == 200, restored.text
    assert restored.json()["purge_at"] is None
    assert [v["number"] for v in restored.json()["versions"]] == [2, 1]
    assert trashed(client, meeting_id) == []
    assert download(client, meeting_id, artifact_id, 2) == 307


def test_deleting_permanently_purges_the_files_and_rows(
    client: TestClient, bots: FakeBots, files: FakeArtifactFiles, settings: Settings
) -> None:
    meeting_id, artifact_id = ready_artifact(client)
    assert trash(client, meeting_id, artifact_id) == 204

    assert trash(client, meeting_id, artifact_id, permanently="true") == 204

    assert files.stored == {}
    assert trashed(client, meeting_id) == []
    restored = client.post(f"/api/meetings/{meeting_id}/artifacts/{artifact_id}/restore")
    assert restored.status_code == 404


def test_an_artifact_being_written_cannot_be_deleted(
    client: TestClient, bots: FakeBots, writer: FakeWriter
) -> None:
    meeting = owner_joins(client)
    writer.hold()
    artifact = request(client, meeting["id"]).json()

    refused = trash(client, meeting["id"], artifact["id"])

    writer.release()
    until_finished(client, meeting["id"])
    assert refused == 409


def test_a_file_store_that_fails_keeps_the_artifact_for_another_try(
    client: TestClient, bots: FakeBots, files: FakeArtifactFiles
) -> None:
    meeting_id, artifact_id = ready_artifact(client)
    files.failing = True

    assert trash(client, meeting_id, artifact_id, permanently="true") == 502

    files.failing = False
    assert len(artifacts(client, meeting_id)) == 1


def test_a_material_deleted_since_marks_the_versions_that_cited_it(
    database_url: str, bots: FakeBots
) -> None:
    model = ScriptedModel(drafting)
    app = build_app(
        make_settings(database_url),
        fast_model=model,
        artifact_model=model,
        artifact_writer=None,
        artifact_files=FakeArtifactFiles(),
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
        request(client, meeting["id"], sources=["shareable"])
        assert until_finished(client, meeting["id"])["drew_on_removed_material"] is False

        client.delete(f"/api/meetings/{meeting['id']}/materials/{material['id']}")

        [listed] = artifacts(client, meeting["id"])
        assert listed["versions"][0]["drew_on_removed_material"] is True
        assert listed["versions"][0]["status"] == "ready"


def test_a_purged_meeting_takes_its_artifacts_files_and_rows(
    client: TestClient, bots: FakeBots, files: FakeArtifactFiles, settings: Settings
) -> None:
    meeting_id, _ = ready_artifact(client)
    in_trash = request(client, meeting_id)
    until_finished(client, meeting_id)
    assert trash(client, meeting_id, in_trash.json()["id"]) == 204
    assert len(files.stored) == 2

    deleted = client.delete(f"/api/meetings/{meeting_id}", params={"permanently": "true"})

    assert deleted.status_code == 204, deleted.text
    assert files.stored == {}
