from collections.abc import Iterator
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from docx import Document
from fastapi.testclient import TestClient

from cocall.api import create_app
from cocall.config import Settings
from cocall.llm import ModelError
from tests.api.conftest import PANEL_BASE, sign_in
from tests.api.test_recall_ingest import EchoSpeech, eventually, join_meeting, spoken
from tests.export.fake_model import FakeCleaningModel
from tests.recall.packets import audio_packet

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings, speech=EchoSpeech(), model=FakeCleaningModel())
    with TestClient(app, base_url=PANEL_BASE) as client:
        yield client


def a_spoken_meeting(client: TestClient) -> UUID:
    """A meeting whose Transcript has two Utterances by Asha, then one by Ravi."""
    meeting_id, ingest_path, _ = join_meeting(client)
    with client.websocket_connect(ingest_path) as recall:
        recall.send_text(audio_packet(participant_id=1, name="Asha", pcm=b"Um seat 1,200 hai."))
        recall.send_text(audio_packet(participant_id=1, name="Asha", pcm=b"Matlab 18% GST."))
        recall.send_text(audio_packet(participant_id=2, name="Ravi", pcm=b"Uh 40 seats."))
        eventually(lambda: len(spoken(client, meeting_id)), 3)
    return meeting_id


def test_the_owner_downloads_the_clean_export_as_markdown(client: TestClient) -> None:
    meeting_id = a_spoken_meeting(client)

    response = client.get(f"/api/meetings/{meeting_id}/export", params={"format": "markdown"})

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/markdown")
    assert response.headers["content-disposition"].startswith("attachment;")
    assert ".md" in response.headers["content-disposition"]
    assert response.text.endswith(
        "## Asha · 00:00:00\n\nseat 1,200 hai. 18% GST.\n\n## Ravi · 00:00:00\n\n40 seats.\n"
    )
    assert spoken(client, meeting_id)[0] == ("Asha", "Um seat 1,200 hai.")


def test_the_owner_downloads_the_clean_export_as_docx_with_a_translation(
    client: TestClient,
) -> None:
    meeting_id = a_spoken_meeting(client)

    response = client.get(
        f"/api/meetings/{meeting_id}/export", params={"format": "docx", "translation": "true"}
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == DOCX_TYPE
    assert ".docx" in response.headers["content-disposition"]
    paragraphs = [p.text for p in Document(BytesIO(response.content)).paragraphs]
    assert paragraphs[2:6] == [
        "Asha · 00:00:00",
        "seat 1,200 hai. 18% GST.",
        "English: EN: seat 1,200 hai. 18% GST.",
        "Ravi · 00:00:00",
    ]


def test_a_delegate_may_export(client: TestClient) -> None:
    meeting_id = a_spoken_meeting(client)
    delegate = f"{uuid4().hex[:12]}@example.com"
    client.post(f"/api/meetings/{meeting_id}/delegates", json={"email": delegate})
    sign_in(client, delegate, name="Ravi Delegate")

    response = client.get(f"/api/meetings/{meeting_id}/export", params={"format": "markdown"})

    assert response.status_code == 200, response.text


def test_nobody_else_may_export(client: TestClient) -> None:
    meeting_id = a_spoken_meeting(client)
    sign_in(client, f"{uuid4().hex[:12]}@example.com", name="Someone Else")

    assert client.get(f"/api/meetings/{meeting_id}/export").status_code == 404
    client.post("/api/auth/sign-out")
    assert client.get(f"/api/meetings/{meeting_id}/export").status_code == 401


class FailingModel:
    async def complete(self, *, system: str, prompt: str, max_output_tokens: int) -> str:
        raise ModelError("Anthropic request failed: overloaded")


def test_a_model_failure_is_reported_as_a_bad_gateway(settings: Settings) -> None:
    app = create_app(settings, speech=EchoSpeech(), model=FailingModel())
    with TestClient(app, base_url=PANEL_BASE) as client:
        meeting_id = a_spoken_meeting(client)

        response = client.get(f"/api/meetings/{meeting_id}/export")

    assert response.status_code == 502
