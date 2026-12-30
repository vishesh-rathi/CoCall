import re
from collections.abc import Iterator
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from docx import Document
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.config import Settings
from app.llm import ModelError
from tests.api.conftest import (
    FRONTEND_BASE,
    build_app,
    eventually,
    join_meeting,
    sign_in,
    sign_out,
    spoken,
)
from tests.export.fake_model import FakeCleaningModel
from tests.fakes.speech import EchoSpeech
from tests.recall.packets import audio_packet

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = build_app(settings, speech=EchoSpeech(), model=FakeCleaningModel())
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        yield client


def a_spoken_meeting(client: TestClient) -> UUID:
    """A meeting whose Transcript has two Utterances by Asha, then one by Ravi."""
    meeting_id, ingest_path, _ = join_meeting(client)
    with client.websocket_connect(ingest_path) as recall:
        recall.send_text(audio_packet(participant_id=1, name="Asha", pcm=b"Um seat 1,200 hai."))
        recall.send_text(audio_packet(participant_id=1, name="Asha", pcm=b"Matlab, 18% GST."))
        recall.send_text(audio_packet(participant_id=2, name="Ravi", pcm=b"Uh 40 seats."))
        eventually(lambda: len(spoken(client, meeting_id)), 3)
    return meeting_id


def test_the_owner_downloads_a_markdown_transcription_timed_in_ist(
    client: TestClient,
) -> None:
    meeting_id = a_spoken_meeting(client)

    response = client.get(
        f"/api/meetings/{meeting_id}/export",
        params={"format": "markdown"},
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/markdown")
    ist_date = r"\d\d-[A-Z][a-z]{2}-\d{4}"
    filename = rf'attachment; filename="meeting-transcription-{ist_date}-{meeting_id.hex[:8]}\.md"'
    assert re.fullmatch(filename, response.headers["content-disposition"])
    markdown = response.text
    assert markdown.startswith("# Meeting Transcription\n\n- **Platform:** Google Meet\n")
    assert "- **Owner:** Asha Rao\n" in markdown
    assert markdown.endswith(
        "### Asha\n\n"
        "**20-Nov-2026 03:45:30 PM** seat 1,200 hai.\n\n"
        "**20-Nov-2026 03:45:30 PM** 18% GST.\n\n"
        "### Ravi\n\n"
        "**20-Nov-2026 03:45:30 PM** 40 seats.\n"
    )
    assert spoken(client, meeting_id)[0] == ("Asha", "Um seat 1,200 hai.")


def test_the_owner_downloads_a_docx_with_a_translation(client: TestClient) -> None:
    meeting_id = a_spoken_meeting(client)

    response = client.get(
        f"/api/meetings/{meeting_id}/export", params={"format": "docx", "translation": "true"}
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == DOCX_TYPE
    paragraphs = [p.text for p in Document(BytesIO(response.content)).paragraphs]
    assert "English: EN: seat 1,200 hai." in paragraphs


def test_a_pdf_is_the_default_download(client: TestClient) -> None:
    meeting_id = a_spoken_meeting(client)

    response = client.get(f"/api/meetings/{meeting_id}/export")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")


def test_a_delegate_may_export(client: TestClient) -> None:
    meeting_id = a_spoken_meeting(client)
    delegate = f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com"
    client.post(f"/api/meetings/{meeting_id}/delegates", json={"email": delegate})
    sign_in(client, delegate, name="Ravi Delegate")

    response = client.get(f"/api/meetings/{meeting_id}/export", params={"format": "markdown"})

    assert response.status_code == 200, response.text


def test_nobody_else_may_export(client: TestClient) -> None:
    meeting_id = a_spoken_meeting(client)
    sign_in(client, f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com", name="Someone Else")

    assert client.get(f"/api/meetings/{meeting_id}/export").status_code == 404
    sign_out(client)
    assert client.get(f"/api/meetings/{meeting_id}/export").status_code == 401


class FailingModel:
    async def answer[T: BaseModel](
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        schema: type[T],
        max_output_tokens: int,
        context: str | None = None,
    ) -> T:
        raise ModelError("OpenRouter request failed: overloaded")


def test_a_model_failure_is_reported_as_a_bad_gateway(settings: Settings) -> None:
    app = build_app(settings, speech=EchoSpeech(), model=FailingModel())
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id = a_spoken_meeting(client)

        response = client.get(f"/api/meetings/{meeting_id}/export")

    assert response.status_code == 502


def test_downloading_again_is_free_but_a_meeting_gets_few_new_exports_a_minute(
    settings: Settings,
) -> None:
    model = FakeCleaningModel()
    limited = settings.model_copy(update={"exports_per_minute": 1})
    app = build_app(limited, speech=EchoSpeech(), model=model)
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id = a_spoken_meeting(client)
        url = f"/api/meetings/{meeting_id}/export"
        markdown = client.get(url, params={"format": "markdown"})
        word = client.get(url, params={"format": "docx"})
        passes = len(model.prompts)

        refused = client.get(url, params={"format": "docx", "translation": "true"})

    assert (markdown.status_code, word.status_code) == (200, 200)
    assert passes == 1
    assert refused.status_code == 429
    assert refused.json()["detail"] == (
        "Several exports of this meeting were just prepared. Please try again in a minute."
    )
    assert 1 <= int(refused.headers["retry-after"]) <= 60
