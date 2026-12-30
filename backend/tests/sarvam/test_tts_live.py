"""Live Bulbul v4 Flash streaming. Run with `uv run pytest -m live -s tests/sarvam/test_tts_live.py`
and SARVAM_API_KEY set; costs a few paise."""

import asyncio
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.sarvam.tts import TtsPool, TtsTiming, Voices

pytestmark = [pytest.mark.live, pytest.mark.asyncio(loop_scope="session")]

SENTENCES = [
    ("hi-IN", "कल सुबह दस बजे टीम की मीटिंग है।"),
    ("hi-IN", "Next Tuesday tak proposal bhej denge."),
    ("ta-IN", "நாளை காலை பத்து மணிக்கு கூட்டம் உள்ளது."),
]


@pytest.mark.parametrize(("language", "text"), SENTENCES)
async def test_bulbul_speaks_and_reports_time_to_first_audio(language: str, text: str) -> None:
    settings = Settings()
    api_key = settings.sarvam_api_key.get_secret_value()
    if not api_key:
        pytest.skip("SARVAM_API_KEY is not configured")
    pool = TtsPool(api_key, TtsTiming(), Voices.from_settings(settings))
    meeting = uuid4()
    loop = asyncio.get_running_loop()
    async with pool.stream(meeting, language) as stream:
        started = loop.time()
        first_audio_s: float | None = None
        pcm = bytearray()
        async for frame in stream.speak("live", text):
            first_audio_s = first_audio_s or loop.time() - started
            pcm.extend(frame.pcm)
    await pool.release(meeting)

    seconds = len(pcm) / 32_000
    print(f"\n{language} {stream.voice.speaker}: first audio {first_audio_s}s, {seconds:.2f}s")
    assert first_audio_s is not None
    assert seconds > 0.5
