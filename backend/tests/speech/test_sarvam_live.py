"""Live probes against real Sarvam. Run with `uv run pytest -m live -s` and SARVAM_API_KEY set."""

import asyncio

import pytest

from cocall.config import Settings
from cocall.speech.sarvam import Final, PoolTiming, SarvamPool

pytestmark = [pytest.mark.live, pytest.mark.asyncio(loop_scope="session")]

SILENCE_SECONDS = 30
HALF_SECOND_OF_SILENCE = bytes(16_000)


async def test_whether_streamed_silence_is_billed() -> None:
    """Settles the open fact in issue 03: does `audio_duration_s` count pure silence?"""
    settings = Settings()
    api_key = settings.sarvam_api_key.get_secret_value()
    if not api_key:
        pytest.skip("SARVAM_API_KEY is not configured")
    pool = SarvamPool(settings.sarvam_stt_ws_url, api_key, 1, PoolTiming(0.3, 0.5, 3))

    async def ignore(_: Final) -> None:
        return None

    stream = await pool.open(ignore)
    await stream.start_utterance()
    for _ in range(SILENCE_SECONDS * 2):
        await stream.send_audio(HALF_SECOND_OF_SILENCE)
        await asyncio.sleep(0.1)
    await stream.end_utterance()
    await stream.end()

    print(f"\nSent {SILENCE_SECONDS} s of silence; audio_duration_s = {stream.audio_duration_s}")
    assert stream.audio_duration_s is not None
