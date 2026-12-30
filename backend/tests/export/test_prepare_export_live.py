"""A real-model export. Run with `uv run pytest -m live -s` and OPENROUTER_API_KEY set."""

import pytest

from app.core.config import Settings
from app.export import prepare_export
from app.export.markdown import to_markdown
from app.llm.openai_compatible import OpenAICompatibleModel
from app.transcript.model import Participant, Script
from tests.export.conftest import ASHA, BEN, DETAILS, EXPORTED_AT, options, said, transcript

pytestmark = pytest.mark.live

COCALL = Participant("cocall", "CoCall")


async def test_a_hinglish_call_is_cleaned_and_translated_with_its_figures_intact() -> None:
    settings = Settings()
    if not settings.openrouter_api_key.get_secret_value():
        pytest.skip("OPENROUTER_API_KEY is not configured")
    stored = transcript(
        said(ASHA, 0, "Um haan toh, matlab, per seat hum 1,200 rupees le rahe hain."),
        said(
            ASHA,
            4,
            "अरे अ एनुअल प्लान पे 10% डिस्काउंट है।",
            code_mixed="Are uh annual plan pe 10% discount hai.",
        ),
        said(BEN, 9, "Okay okay, so for 40 seats, 2 years, what is the total?"),
        # Numbers said in words, as speech-to-text sometimes writes them, become digits.
        said(
            COCALL,
            14,
            "चालीस सीटों पर दो साल के लिए कुल छियानवे हज़ार रुपये होंगे, और एनुअल प्लान पर दस "
            "प्रतिशत की छूट मिलेगी। अगली मीटिंग पाँच दिसंबर दो हज़ार छब्बीस को है।",
            code_mixed="Chaalees seaton par do saal ke liye kul chhiyaanave hazaar rupaye honge, "
            "aur annual plan par das pratishat ki chhoot milegi. Agli meeting paanch December do "
            "hazaar chhabbees ko hai.",
        ),
    )

    export = await prepare_export(
        stored,
        DETAILS,
        options(Script.NATIVE, Script.CODE_MIXED, translation=True),
        OpenAICompatibleModel.from_settings(settings, effort=settings.llm_effort),
        exported_at=EXPORTED_AT,
    )

    print("\n" + to_markdown(export).decode())
    assert "1,200" in export.entries[0].texts[Script.NATIVE]
    assert "10%" in export.entries[1].texts[Script.NATIVE]
    assert "10%" in export.entries[1].texts[Script.CODE_MIXED]
    assert all(entry.translation for entry in export.entries)
    for text in (*export.entries[3].texts.values(), export.entries[3].translation or ""):
        assert "96,000" in text
        assert "10%" in text
        assert "05-Dec-2026" in text
