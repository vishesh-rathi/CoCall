from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.api.conftest import (
    FRONTEND_BASE,
    build_app,
    eventually,
    join_meeting,
    open_live,
    sign_in,
    subscribed,
    wait_until_ready,
)
from tests.fakes.speech import EchoSpeech
from tests.llm.scripted_model import Request, ScriptedModel
from tests.recall.packets import audio_packet
from tests.verifier.fakes import FixedDecisions


def fast(request: Request) -> dict[str, Any]:
    if "keyterms" in request.schema.model_fields:
        return {"keyterms": []}
    turn = request.prompt.rsplit("<turn_to_check>", 1)[1]
    if "30 lakh" in turn:
        return {"claims": [{"text": "Enterprise costs 30 lakh.", "specific": True}]}
    if "500 seats" in turn:
        return {"claims": [{"text": "Enterprise covers 500 seats.", "specific": True}]}
    if "blue" in turn:
        return {"claims": [{"text": "The logo is blue.", "specific": True}]}
    return {"claims": []}


def frontier(request: Request) -> dict[str, Any]:
    claim = request.prompt.rsplit("<claim", 1)[1]
    if "30 lakh" in claim:
        return {
            "outcome": "contradicted",
            "confidence": "high",
            "passage": "P1",
            "quote": "Enterprise: 40 lakh",
            "correction": "pricing.txt says Enterprise is 40 lakh.",
        }
    if "500 seats" in claim:
        return {
            "outcome": "supported",
            "confidence": "high",
            "passage": "P1",
            "quote": "up to 500 seats",
            "correction": None,
        }
    return {
        "outcome": "unverifiable",
        "confidence": "low",
        "passage": None,
        "quote": None,
        "correction": None,
    }


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = build_app(
        settings,
        speech=EchoSpeech(),
        model=ScriptedModel(frontier),
        fast_model=ScriptedModel(fast),
        decision_models=(FixedDecisions(p=1.0), FixedDecisions(), FixedDecisions()),
    )
    with TestClient(app, base_url=FRONTEND_BASE) as client:
        yield client


def with_pricing(client: TestClient) -> tuple[Any, str]:
    meeting_id, ingest_path, _ = join_meeting(client)
    response = client.post(
        f"/api/meetings/{meeting_id}/materials",
        files={"file": ("pricing.txt", b"Enterprise: 40 lakh, up to 500 seats")},
    )
    assert response.status_code == 201, response.text
    wait_until_ready(client, str(meeting_id))
    return meeting_id, ingest_path


def test_a_correction_arrives_live_after_its_utterance(client: TestClient) -> None:
    meeting_id, ingest_path = with_pricing(client)

    with open_live(client, meeting_id) as frontend:
        subscribed(frontend)
        with client.websocket_connect(ingest_path) as recall:
            recall.send_text(audio_packet(name="Ravi", pcm=b"Enterprise is 30 lakh only"))
            utterance = frontend.receive_json()
            verdict = frontend.receive_json()

    assert utterance["type"] == "utterance"
    assert verdict["type"] == "verdict"
    assert verdict["verdict"] == {
        "id": verdict["verdict"]["id"],
        "utterance_id": utterance["utterance"]["id"],
        "claim": "Enterprise costs 30 lakh.",
        "outcome": "contradicted",
        "correction": "pricing.txt says Enterprise is 40 lakh.",
        "findings": [
            {
                "source": "materials",
                "outcome": "contradicted",
                "citation": {
                    "kind": "material",
                    "material_id": verdict["verdict"]["findings"][0]["citation"]["material_id"],
                    "filename": "pricing.txt",
                    "location": "",
                    "passage": "Enterprise: 40 lakh, up to 500 seats",
                    "quote": "Enterprise: 40 lakh",
                },
                "correction": "pricing.txt says Enterprise is 40 lakh.",
            }
        ],
    }


def test_the_panel_catches_up_on_corrections_and_supported_claims_only(
    client: TestClient,
) -> None:
    meeting_id, ingest_path = with_pricing(client)

    with client.websocket_connect(ingest_path) as recall:
        recall.send_text(audio_packet(name="Ravi", pcm=b"Enterprise is 30 lakh only"))
        recall.send_text(audio_packet(name="Ravi", pcm=b"It covers 500 seats."))
        recall.send_text(audio_packet(name="Ravi", pcm=b"Our logo is blue"))
        eventually(
            lambda: sorted(
                v["outcome"] for v in client.get(f"/api/meetings/{meeting_id}/verdicts").json()
            ),
            ["contradicted", "supported"],
        )

    [supported] = [
        v
        for v in client.get(f"/api/meetings/{meeting_id}/verdicts").json()
        if v["outcome"] == "supported"
    ]
    assert supported["findings"][0]["citation"]["quote"] == "up to 500 seats"
    assert supported["correction"] is None


def test_only_the_owner_and_delegates_see_verdicts(client: TestClient) -> None:
    meeting_id, _ = with_pricing(client)

    sign_in(client, "stranger@example.com")

    assert client.get(f"/api/meetings/{meeting_id}/verdicts").status_code == 404
