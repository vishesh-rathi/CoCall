"""A real-model Clean Export. Run with `uv run pytest -m live -s` and ANTHROPIC_API_KEY set."""

import pytest

from cocall.config import Settings
from cocall.export import clean_export, to_markdown
from cocall.llm import AnthropicModel
from tests.export.test_clean_export import ASHA, BEN, said, transcript

pytestmark = pytest.mark.live


async def test_a_hinglish_call_is_cleaned_and_translated_with_its_figures_intact() -> None:
    settings = Settings()
    if not settings.anthropic_api_key.get_secret_value():
        pytest.skip("ANTHROPIC_API_KEY is not configured")
    stored = transcript(
        said(ASHA, 0, "Um haan toh, matlab, per seat hum 1,200 rupees le rahe hain."),
        said(ASHA, 4, "Aur uh annual plan pe 10% discount hai."),
        said(BEN, 9, "Okay okay, so for 40 seats, 2 years, what is the total?"),
    )

    model = AnthropicModel.from_settings(settings)

    export = await clean_export(stored, model, include_translation=True)

    print("\n" + to_markdown(export))
    assert len(export.turns) == 2
    assert "1,200" in export.turns[0].text
    assert "10%" in export.turns[0].text
    assert all(turn.translation for turn in export.turns)
