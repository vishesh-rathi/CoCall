"""A spoken answer against the real services: OpenRouter streams it, it is cut into sentences,
and Bulbul v4 Flash speaks each one. Run with `uv run pytest -m live -s
tests/voice/test_spoken_live.py`, OPENROUTER_API_KEY and SARVAM_API_KEY set; costs about a rupee
at most. Prints the timings and the answer, for a person to judge."""

import asyncio
from uuid import uuid4

import pytest

from app.answers.prompts import spoken_system
from app.answers.spoken import SPOKEN_OUTPUT_TOKENS
from app.core.config import Settings
from app.llm.openai_compatible import OpenAICompatibleModel
from app.sarvam.tts import TtsPool, TtsTiming, Voices
from app.voice.speakable import spoken_sentences

pytestmark = [pytest.mark.live, pytest.mark.asyncio(loop_scope="session")]

TRANSCRIPT = """<passages>
<passage id="P1" material="pricing.pdf" location="page 2">
Enterprise plan: Rs 40,00,000 per year. Delivery within 21 days of signing.
</passage>
</passages>

<transcript>
[10:02] Priya: We can deliver on the fifth of January if you sign this week.
[10:03] Ben: And payment terms?
[10:03] Priya: Half on signing, half on delivery.
</transcript>

"""

QUESTIONS = [
    ("en-IN", "when is delivery and what are the payment terms?"),
    ("hi-IN", "डिलीवरी कब होगी और पेमेंट कैसे करना है?"),
    ("hi-IN", "delivery kab hogi aur enterprise ka price kya hai?"),
]


@pytest.mark.parametrize(("language", "question"), QUESTIONS)
async def test_a_spoken_answer_streams_and_is_spoken_sentence_by_sentence(
    language: str, question: str
) -> None:
    settings = Settings()
    if not (
        settings.openrouter_api_key.get_secret_value()
        and settings.sarvam_api_key.get_secret_value()
    ):
        pytest.skip("OPENROUTER_API_KEY and SARVAM_API_KEY are needed")
    model = OpenAICompatibleModel.from_settings(
        settings,
        model_id=settings.voice_llm_model or settings.answer_llm_model,
        effort=settings.answer_llm_effort,
    )
    pool = TtsPool(
        settings.sarvam_api_key.get_secret_value(),
        TtsTiming(),
        Voices.from_settings(settings),
    )
    meeting = uuid4()
    pool.keep_warm(meeting, language)
    await asyncio.sleep(1.0)  # as in a meeting: the page came up well before the question
    loop = asyncio.get_running_loop()
    started = loop.time()
    marks: dict[str, float] = {}
    said: list[str] = []
    seconds = 0.0
    text = model.stream(
        task="a-task",
        system=spoken_system(language, 400, web=""),
        prompt=f'{TRANSCRIPT}<question asked_by="Ben">\n{question}\n</question>',
        max_output_tokens=SPOKEN_OUTPUT_TOKENS,
    )
    async with pool.stream(meeting, language) as stream:
        async for sentence in spoken_sentences(text, 400):
            marks.setdefault("first sentence", loop.time() - started)
            said.append(sentence)
            async for frame in stream.speak(str(len(said)), sentence):
                marks.setdefault("first audio", loop.time() - started)
                seconds += len(frame.pcm) / 32_000
    await pool.release(meeting)

    model_id = settings.voice_llm_model or settings.answer_llm_model
    print(f"\n[{language}] {question}\n  model: {model_id}")
    print("  " + ", ".join(f"{k} {v * 1000:.0f} ms" for k, v in marks.items()))
    print(f"  {seconds:.1f}s of speech, {sum(map(len, said))} characters:")
    for sentence in said:
        print(f"    {sentence}")
    assert said
    assert sum(map(len, said)) <= 400
    assert seconds > 1
