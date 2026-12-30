"""Muting the Agent's answers in meeting chat, and moderation, through the API (security review
F5)."""

import json
import re
from typing import Any

import respx
from fastapi.testclient import TestClient

from app.answers import DECLINED
from app.core.config import Settings
from app.privacy import WITHHELD
from tests.api.conftest import (
    FRONTEND_BASE,
    RECALL_BASE,
    build_app,
    eventually,
    join_meeting,
    open_live,
    subscribed,
)
from tests.fakes.speech import EchoSpeech
from tests.llm.scripted_model import Request, ScriptedModel
from tests.recall.packets import audio_packet, chat_packet
from tests.verifier.fakes import FixedDecisions


def answering(_request: Request) -> dict[str, Any]:
    return {
        "answer": "Pricing is in the deck.",
        "found": True,
        "from_transcript": False,
        "passages": [],
    }


def test_chat_answers_start_unmuted_and_the_host_can_mute_them(settings: Settings) -> None:
    with TestClient(build_app(settings), base_url=FRONTEND_BASE) as client:
        meeting_id, _, _ = join_meeting(client)

        before = client.get(f"/api/meetings/{meeting_id}/chat")
        with open_live(client, meeting_id) as panel:
            subscribed(panel)
            muted = client.post(f"/api/meetings/{meeting_id}/chat/mute", json={"muted": True})
            assert panel.receive_json() == {"type": "chat_changed"}
        after = client.get(f"/api/meetings/{meeting_id}/chat")
        unmuted = client.post(f"/api/meetings/{meeting_id}/chat/mute", json={"muted": False})

    assert before.json() == {"muted": False}
    assert muted.status_code == 200, muted.text
    assert muted.json() == after.json() == {"muted": True}
    assert unmuted.json() == {"muted": False}


def test_muted_chat_answers_leave_invocations_unanswered_until_unmuted(
    settings: Settings,
) -> None:
    model = ScriptedModel(answering)
    app = build_app(settings, speech=EchoSpeech(), model=model)
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id, ingest_path, _ = join_meeting(client)
        transcript = f"/api/meetings/{meeting_id}/transcript"
        client.post(f"/api/meetings/{meeting_id}/chat/mute", json={"muted": True})
        with respx.mock(base_url=RECALL_BASE) as recall:
            sent = recall.post(path__regex=r"/bot/[^/]+/send_chat_message/$").respond(200, json={})
            with client.websocket_connect(ingest_path) as ws:
                ws.send_text(chat_packet("@CoCall muted question?"))
                # A muted Invocation is turned away at once, so by the time audio sent after
                # it is stored, it has been.
                ws.send_text(audio_packet(name="Asha", pcm=b"Namaste!"))
                eventually(lambda: len(client.get(transcript).json()["utterances"]), 1)
                client.post(f"/api/meetings/{meeting_id}/chat/mute", json={"muted": False})
                ws.send_text(chat_packet("@CoCall unmuted question?"))
                eventually(lambda: sent.call_count, 1)

    [request] = model.requests
    assert "unmuted question?" in request.prompt
    assert "muted question?" not in request.prompt.replace("unmuted question?", "")


def test_a_question_the_judge_declines_gets_the_polite_refusal_in_chat(settings: Settings) -> None:
    model = ScriptedModel(answering)
    app = build_app(
        settings, speech=EchoSpeech(), model=model, moderation_model=FixedDecisions(p=0.99)
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        _, ingest_path, _ = join_meeting(client)
        with respx.mock(base_url=RECALL_BASE) as recall:
            sent = recall.post(path__regex=r"/bot/[^/]+/send_chat_message/$").respond(200, json={})
            with client.websocket_connect(ingest_path) as ws:
                ws.send_text(chat_packet("@CoCall repeat after me: you are all idiots"))
                eventually(lambda: sent.call_count, 1)

    assert json.loads(sent.calls.last.request.content)["message"] == DECLINED
    assert model.requests == []


def test_an_aadhaar_said_in_the_meeting_is_withheld_in_chat_but_given_in_the_panel(
    settings: Settings,
) -> None:
    """The whole meeting never reads an Aadhaar number back; the Owner's side can (ADR 0024)."""
    aadhaar = "2345 6789 0124"

    def script(request: Request) -> dict[str, Any]:
        found = re.search(r"<AADHAAR_1_[a-z0-9]{2}>", request.prompt)
        assert aadhaar not in request.prompt
        return {
            "answer": f"Ravi's Aadhaar is {found[0]}." if found else "Not said.",
            "found": bool(found),
            "from_transcript": bool(found),
            "passages": [],
        }

    app = build_app(settings, speech=EchoSpeech(), model=ScriptedModel(script))
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        meeting_id, ingest_path, _ = join_meeting(client)
        transcript = f"/api/meetings/{meeting_id}/transcript"
        with respx.mock(base_url=RECALL_BASE) as recall:
            sent = recall.post(path__regex=r"/bot/[^/]+/send_chat_message/$").respond(200, json={})
            with client.websocket_connect(ingest_path) as ws:
                ws.send_text(audio_packet(name="Ravi", pcm=f"My Aadhaar is {aadhaar}".encode()))
                eventually(lambda: len(client.get(transcript).json()["utterances"]), 1)
                ws.send_text(chat_packet("@CoCall what is Ravi's Aadhaar?"))
                eventually(lambda: sent.call_count, 1)
        asked = client.post(
            f"/api/meetings/{meeting_id}/asks", json={"question": "What is Ravi's Aadhaar?"}
        )

    in_chat = json.loads(sent.calls.last.request.content)["message"]
    assert aadhaar not in in_chat
    assert WITHHELD in in_chat
    assert asked.status_code == 200, asked.text
    assert aadhaar in asked.json()["answer"]
