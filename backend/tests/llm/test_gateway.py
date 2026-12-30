from typing import Any

import pytest

from app.core.config import Settings
from app.llm import Gateway, Role
from app.llm.openai_compatible import OpenAICompatibleModel
from app.llm.providers import llm_provider

ANSWERING = {"model_id": "vendor/quick", "effort": "minimal"}


@pytest.fixture
def built(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """What each model was built with."""
    built: list[dict[str, Any]] = []

    def from_settings(settings: Settings, **options: Any) -> OpenAICompatibleModel:
        built.append({"model_id": options["model_id"], "effort": options["effort"]})
        return OpenAICompatibleModel(None, llm_provider(settings), options["model_id"])

    monkeypatch.setattr(OpenAICompatibleModel, "from_settings", from_settings)
    return built


def a_gateway(voice_llm_model: str = "") -> Gateway:
    settings = Settings(
        llm_model="vendor/careful",
        llm_effort="low",
        answer_llm_model="vendor/quick",
        answer_llm_effort="minimal",
        voice_llm_model=voice_llm_model,
        artifact_llm_model="vendor/writer",
    )
    return Gateway(settings, None)


@pytest.mark.parametrize("role", [Role.ANSWER_MEETING, Role.ANSWER_PANEL])
def test_written_answers_come_from_the_answer_model_at_its_effort(
    built: list[dict[str, Any]], role: Role
) -> None:
    a_gateway().model(role)

    assert built == [ANSWERING]


def test_spoken_answers_come_from_the_answer_model_unless_they_have_their_own(
    built: list[dict[str, Any]],
) -> None:
    a_gateway().streaming(Role.VOICE)
    a_gateway(voice_llm_model="vendor/voice").streaming(Role.VOICE)

    assert built == [ANSWERING, {"model_id": "vendor/voice", "effort": "minimal"}]


def test_verdicts_and_exports_have_their_own_model_and_effort(
    built: list[dict[str, Any]],
) -> None:
    a_gateway().model(Role.CAREFUL)

    assert built == [{"model_id": "vendor/careful", "effort": "low"}]


def test_artifacts_come_from_their_own_model_at_its_default_effort(
    built: list[dict[str, Any]],
) -> None:
    a_gateway().model(Role.ARTIFACT)

    assert built == [{"model_id": "vendor/writer", "effort": None}]
