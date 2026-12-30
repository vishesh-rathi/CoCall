import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import replace
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.sarvam.tts import (
    AudioFrame,
    SarvamTtsAuthError,
    SarvamTtsCreditsError,
    SarvamTtsError,
    SarvamTtsUnavailableError,
    SarvamTtsVoiceError,
    TtsPool,
    TtsStream,
    TtsTiming,
    Voice,
    Voices,
    speaker_id,
)
from tests.sarvam.fake_tts import API_KEY, FakeSarvamTts, running_fake_sarvam_tts
from tests.waiting import until

TIMING = TtsTiming(
    open_spacing_s=0.0,
    retry_backoff_s=0.01,
    max_open_attempts=3,
    open_timeout_s=2.0,
    keepalive_s=20.0,
    first_audio_timeout_s=2.0,
)


@pytest.fixture
async def fake() -> AsyncGenerator[FakeSarvamTts]:
    async with running_fake_sarvam_tts() as fake:
        yield fake


def pool_for(
    fake: FakeSarvamTts,
    timing: TtsTiming = TIMING,
    key: str = API_KEY,
    voices: Voices | None = None,
) -> TtsPool:
    return TtsPool(key, timing, voices or Voices(), url=fake.url, cloned_url=fake.cloned_url)


async def spoken(stream: TtsStream, segment_id: str, text: str) -> list[AudioFrame]:
    return [frame async for frame in stream.speak(segment_id, text)]


async def warmed(fake: FakeSarvamTts, count: int = 2) -> None:
    """`count` sockets are open and past the pool's brief wait for an early rejection."""
    await until(lambda: fake.open_count == count)
    await asyncio.sleep(0.3)


async def with_stream(
    pool: TtsPool, use: Callable[[TtsStream], Awaitable[None]], language: str = "hi-IN"
) -> None:
    async with pool.stream(uuid4(), language) as stream:
        await use(stream)


async def test_config_is_sent_first_with_the_voice_and_audio_format(fake: FakeSarvamTts) -> None:
    pool = pool_for(fake)
    meeting = uuid4()
    async with pool.stream(meeting, "ta-IN") as stream:
        await spoken(stream, "s1", "வணக்கம்")
    await pool.release(meeting)

    conn = fake.accepted[0]
    assert conn.query == {"model": "bulbul:v4-flash", "send_completion_event": "true"}
    assert conn.headers["api-subscription-key"] == API_KEY
    assert conn.types[0] == "config"
    assert conn.messages[0]["data"] | {} == {
        "language_code": "ta-IN",
        "speaker": "gokul_ta_narration",
        "pace": 1.0,
        "temperature": 0.6,
        "speech_sample_rate": 16000,
        "output_audio_codec": "linear16",
        "enable_preprocessing": True,
    }


async def test_each_segment_is_flushed_and_its_audio_tagged_until_its_final(
    fake: FakeSarvamTts,
) -> None:
    pool = pool_for(fake)
    meeting = uuid4()
    async with pool.stream(meeting, "hi-IN") as stream:
        first = await spoken(stream, "s1", "Next Tuesday tak")
        second = await spoken(stream, "s2", "proposal bhej denge")
        assert not stream.busy
    await pool.release(meeting)

    assert {f.segment_id for f in first} == {"s1"}
    assert {f.segment_id for f in second} == {"s2"}
    assert b"".join(f.pcm for f in first) == b"Next Tuesday tak"
    assert b"".join(f.pcm for f in second) == b"proposal bhej denge"
    used = next(c for c in fake.accepted if c.texts)
    assert used.types[1:] == ["text", "flush", "text", "flush"]


async def test_long_text_is_sent_in_pieces_sarvam_accepts(fake: FakeSarvamTts) -> None:
    fake.chunk_bytes = 1_000
    text = "a" * 6_000
    pool = pool_for(fake)
    meeting = uuid4()
    async with pool.stream(meeting, "en-IN") as stream:
        audio = b"".join(f.pcm for f in await spoken(stream, "s1", text))
    await pool.release(meeting)

    used = next(c for c in fake.accepted if c.texts)
    assert [len(t) for t in used.texts] == [2_500, 2_500, 1_000]
    assert audio == text.encode()


async def test_closing_mid_segment_yields_nothing_more(fake: FakeSarvamTts) -> None:
    fake.chunk_delay_s = 0.05
    pool = pool_for(fake)
    meeting = uuid4()
    frames: list[AudioFrame] = []
    async with pool.stream(meeting, "hi-IN") as stream:
        async for frame in stream.speak("s1", "a long answer nobody wants"):
            frames.append(frame)
            await stream.close()
        assert stream.closed
    await pool.release(meeting)

    assert len(frames) == 1


async def test_an_abandoned_stream_is_closed_and_the_spare_speaks_next(
    fake: FakeSarvamTts,
) -> None:
    fake.chunk_delay_s = 0.05
    pool = pool_for(fake)
    meeting = uuid4()
    pool.keep_warm(meeting, "hi-IN")
    await warmed(fake)
    warm = list(fake.accepted)

    async with pool.stream(meeting, "hi-IN") as stream:
        async for _ in stream.speak("s1", "interrupted answer"):
            break
    async with pool.stream(meeting, "hi-IN") as stream:
        frames = await spoken(stream, "s2", "next answer")
    await pool.release(meeting)

    assert b"".join(f.pcm for f in frames) == b"next answer"
    assert [c.texts for c in warm] == [["interrupted answer"], ["next answer"]]
    assert warm[0].closed


async def test_a_finished_stream_is_kept_warm_for_the_next_answer(fake: FakeSarvamTts) -> None:
    pool = pool_for(fake)
    meeting = uuid4()
    for n in range(3):
        async with pool.stream(meeting, "hi-IN") as stream:
            await spoken(stream, f"s{n}", "haan")
    await until(lambda: fake.open_count == 2)
    await pool.release(meeting)

    assert len(fake.accepted) == 2
    await until(lambda: fake.open_count == 0)


async def test_a_released_meeting_gets_no_warm_streams_again(fake: FakeSarvamTts) -> None:
    """A last stream asked for after the meeting was released (an answer still winding down)
    is closed after use; it must not leave warm streams open that nothing would release."""
    pool = pool_for(fake)
    meeting = uuid4()
    pool.keep_warm(meeting, "hi-IN")
    await warmed(fake)
    await pool.release(meeting)
    await until(lambda: fake.open_count == 0)

    async with pool.stream(meeting, "hi-IN") as stream:
        await spoken(stream, "late", "haan")
    await asyncio.sleep(0.3)

    assert fake.open_count == 0


async def test_a_new_stream_is_opened_again_after_a_1003_burst_rejection(
    fake: FakeSarvamTts,
) -> None:
    fake.close_rejections = 1
    fake.http_rejections = [429]
    pool = pool_for(fake)

    async def speaks(stream: TtsStream) -> None:
        assert b"".join(f.pcm for f in await spoken(stream, "s1", "ok")) == b"ok"

    await with_stream(pool, speaks)
    await pool.aclose()
    assert any(c.rejected for c in fake.connections)


async def test_opening_gives_up_after_repeated_rejections(fake: FakeSarvamTts) -> None:
    fake.close_rejections = 10
    pool = pool_for(fake)

    with pytest.raises(SarvamTtsUnavailableError):
        async with pool.stream(uuid4(), "hi-IN"):
            pass
    await pool.aclose()


async def test_giving_up_on_a_stream_does_not_wait_out_one_more_backoff(
    fake: FakeSarvamTts,
) -> None:
    fake.http_rejections = [429]
    pool = pool_for(fake, replace(TIMING, max_open_attempts=1, retry_backoff_s=10.0))

    async with asyncio.timeout(2):
        with pytest.raises(SarvamTtsUnavailableError):
            await pool.synthesize("hi-IN", "ok")


async def test_new_streams_are_paced_apart(fake: FakeSarvamTts) -> None:
    spacing = 0.15
    pool = pool_for(fake, replace(TIMING, open_spacing_s=spacing))
    meeting = uuid4()
    loop = asyncio.get_running_loop()
    started = loop.time()
    pool.keep_warm(meeting, "hi-IN")
    await until(lambda: fake.open_count == 2)
    elapsed = loop.time() - started
    await pool.release(meeting)

    assert elapsed >= spacing


async def test_an_idle_stream_is_kept_alive_with_pings(fake: FakeSarvamTts) -> None:
    fake.inactivity_timeout_s = 0.5
    pool = pool_for(fake, replace(TIMING, keepalive_s=0.1))
    meeting = uuid4()
    async with pool.stream(meeting, "hi-IN") as stream:
        await asyncio.sleep(0.8)
        frames = await spoken(stream, "s1", "still here")
    await pool.release(meeting)

    assert b"".join(f.pcm for f in frames) == b"still here"
    assert any("ping" in c.types for c in fake.accepted)


async def test_a_stream_sarvam_closed_while_idle_is_replaced(fake: FakeSarvamTts) -> None:
    fake.inactivity_timeout_s = 0.2
    pool = pool_for(fake)
    meeting = uuid4()
    pool.keep_warm(meeting, "hi-IN")
    await until(lambda: len(fake.accepted) >= 2)
    fake.inactivity_timeout_s = None
    await until(lambda: len(fake.accepted) >= 4 and fake.open_count == 2)

    async with pool.stream(meeting, "hi-IN") as stream:
        frames = await spoken(stream, "s1", "fresh")
    await pool.release(meeting)
    assert b"".join(f.pcm for f in frames) == b"fresh"


async def test_unknown_messages_are_skipped(fake: FakeSarvamTts) -> None:
    fake.unknown_before_audio = True
    pool = pool_for(fake)

    async def speaks(stream: TtsStream) -> None:
        assert b"".join(f.pcm for f in await spoken(stream, "s1", "theek hai")) == b"theek hai"

    await with_stream(pool, speaks)
    await pool.aclose()


async def test_a_sarvam_error_raises(fake: FakeSarvamTts) -> None:
    fake.error_on_flush = 422
    pool = pool_for(fake)

    async def fails(stream: TtsStream) -> None:
        with pytest.raises(SarvamTtsError, match="422"):
            await spoken(stream, "s1", "x")
        assert stream.busy

    await with_stream(pool, fails)
    await pool.aclose()


async def test_no_audio_in_time_raises(fake: FakeSarvamTts) -> None:
    fake.silent = True
    pool = pool_for(fake, replace(TIMING, first_audio_timeout_s=0.2))

    async def times_out(stream: TtsStream) -> None:
        with pytest.raises(SarvamTtsError, match="no audio"):
            await spoken(stream, "s1", "x")

    await with_stream(pool, times_out)
    await pool.aclose()


async def test_a_rejected_key_is_an_auth_error(fake: FakeSarvamTts) -> None:
    pool = pool_for(fake, key="wrong")

    with pytest.raises(SarvamTtsAuthError):
        async with pool.stream(uuid4(), "hi-IN"):
            pass
    await pool.aclose()


async def test_out_of_credits_is_its_own_error_and_logged_loudly(
    fake: FakeSarvamTts, caplog: pytest.LogCaptureFixture
) -> None:
    fake.http_rejections = [402] * 5
    pool = pool_for(fake)

    with pytest.raises(SarvamTtsCreditsError):
        async with pool.stream(uuid4(), "hi-IN"):
            pass
    await pool.aclose()
    assert any(r.levelno == logging.ERROR and "402" in r.message for r in caplog.records)


async def test_each_segment_logs_ids_and_timing_never_the_text(
    fake: FakeSarvamTts, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.sarvam.tts")
    pool = pool_for(fake)

    async def speaks(stream: TtsStream) -> None:
        await spoken(stream, "seg-42", "secret plan")

    await with_stream(pool, speaks)
    await pool.aclose()

    lines = [r.getMessage() for r in caplog.records]
    assert any("seg-42" in line and "11 characters" in line for line in lines)
    assert not any("secret plan" in line for line in lines)


async def test_switching_language_opens_streams_in_the_new_voice(fake: FakeSarvamTts) -> None:
    pool = pool_for(fake)
    meeting = uuid4()
    pool.keep_warm(meeting, "hi-IN")
    await until(lambda: fake.open_count == 2)
    async with pool.stream(meeting, "te") as stream:
        assert stream.voice == Voice("te-IN", "kavitha_te_conversation")
        await spoken(stream, "s1", "సరే")

    def telugu_streams() -> int:
        languages = [c.messages[0]["data"]["language_code"] for c in fake.accepted if c.messages]
        return languages.count("te-IN")

    await until(lambda: telugu_streams() >= 2)
    await pool.release(meeting)


def test_hindi_and_english_share_one_voice() -> None:
    voices = Voices()
    assert voices.for_language("hi-IN").speaker == voices.for_language("en-IN").speaker


@pytest.mark.parametrize(
    ("language", "code"),
    [
        ("hi", "hi-IN"),
        ("hi-IN", "hi-IN"),
        ("TA-in", "ta-IN"),
        ("or", "od-IN"),
        ("en-US", "en-IN"),
        ("fr-FR", "en-IN"),
        (None, "en-IN"),
        ("not a tag", "en-IN"),
    ],
)
def test_a_language_resolves_to_a_supported_code(language: str | None, code: str) -> None:
    assert Voices().for_language(language).language_code == code


def test_malayalam_and_odia_borrow_a_voice() -> None:
    voices = Voices()
    assert voices.for_language("ml-IN").speaker
    assert voices.for_language("od-IN").speaker == voices.for_language("ml-IN").speaker


def test_overrides_replace_the_chosen_voice() -> None:
    settings = Settings(voice_speakers={"ta": "aravind_ta_ads"})
    voices = Voices.from_settings(settings)
    assert voices.for_language("ta-IN") == Voice("ta-IN", "aravind_ta_ads")


@pytest.mark.parametrize(
    "overrides",
    [{"fr-FR": "shubh_enhi_ads"}, {"xx": "shubh_enhi_ads"}, {"ta-IN": "Aravind"}],
)
def test_bad_overrides_are_refused(overrides: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="VOICE_SPEAKERS"):
        Voices(overrides)


async def test_a_phrase_is_synthesised_whole_on_a_stream_of_its_own(fake: FakeSarvamTts) -> None:
    pool = pool_for(fake)
    try:
        pcm = await pool.synthesize("ta-IN", "ஒரு நொடி")
    finally:
        await pool.aclose()

    assert pcm == "ஒரு நொடி".encode()
    (connection,) = fake.connections
    assert connection.messages[0]["data"]["language_code"] == "ta-IN"
    await until(lambda: connection.closed)


CLONED = "svc-01a0cf16-fc22-79bf-8399-c9723ce4b066"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("simran_enhi_companion", "simran_enhi_companion"),
        (" ritu_hi_customer ", "ritu_hi_customer"),
        (CLONED, CLONED),
        (CLONED.upper().replace("SVC-", "svc-"), CLONED),
        (CLONED.removeprefix("svc-"), CLONED),
    ],
)
def test_a_voice_is_a_bulbul_speaker_or_a_cloned_voice_id(value: str, expected: str) -> None:
    assert speaker_id(value) == expected


@pytest.mark.parametrize("value", ["Aravind", "svc-123", "01a0cf16", "voice id"])
def test_anything_else_is_refused_naming_the_setting(value: str) -> None:
    with pytest.raises(ValueError, match="VOICE_SPEAKER"):
        speaker_id(value)


def test_one_voice_speaks_every_language_unless_a_language_overrides_it() -> None:
    settings = Settings(voice_speaker=CLONED, voice_speakers={"ta-IN": "aravind_ta_ads"})
    voices = Voices.from_settings(settings)
    assert voices.for_language("hi-IN") == Voice("hi-IN", CLONED)
    assert voices.for_language("en-IN") == Voice("en-IN", CLONED)
    assert voices.for_language("ta-IN") == Voice("ta-IN", "aravind_ta_ads")
    assert voices.for_language("hi-IN").cloned


def test_the_voice_setting_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOICE_SPEAKER", "simran_enhi_companion")
    assert Voices.from_settings(Settings()).for_language("hi").speaker == "simran_enhi_companion"


async def test_a_cloned_voice_speaks_through_the_cloning_socket(fake: FakeSarvamTts) -> None:
    pool = pool_for(fake, voices=Voices(speaker=CLONED))
    try:
        pcm = await pool.synthesize("hi-IN", "एक सेकंड।")
    finally:
        await pool.aclose()

    assert pcm == "एक सेकंड।".encode()
    (connection,) = fake.connections
    assert connection.path == "/voices/clone/ws"
    assert "model" not in connection.query
    assert connection.messages[0]["data"] == {
        "voice_id": CLONED,
        "target_language_code": "hi-IN",
        "pace": 1.0,
        "speech_sample_rate": 16_000,
        "output_audio_codec": "linear16",
        "enable_pretts": True,
    }


async def test_a_voice_sarvam_refuses_gives_way_to_the_default_with_a_loud_log(
    fake: FakeSarvamTts, caplog: pytest.LogCaptureFixture
) -> None:
    fake.refused_voices = {CLONED}
    voices = Voices(speaker=CLONED)
    pool = pool_for(fake, voices=voices)
    meeting = uuid4()
    try:
        with caplog.at_level(logging.ERROR, logger="app.sarvam.tts"):
            async with pool.stream(meeting, "hi-IN") as stream:
                assert b"".join([f.pcm async for f in stream.speak("1", "नमस्ते")]) == "नमस्ते".encode()
            async with pool.stream(meeting, "hi-IN") as stream:
                assert stream.voice == Voice("hi-IN", "shubh_enhi_companion")
    finally:
        await pool.aclose()

    assert voices.for_language("en-IN") == Voice("en-IN", "shubh_enhi_companion")
    assert fake.connections[0].path == "/voices/clone/ws"
    assert all(c.path == "/text-to-speech/ws" for c in fake.accepted)
    refusals = [r for r in caplog.records if "refused the configured voice" in r.message]
    assert len(refusals) == 1


async def test_the_default_voice_refused_is_an_error(fake: FakeSarvamTts) -> None:
    fake.refused_voices = {"shubh_enhi_companion"}
    pool = pool_for(fake)
    try:
        with pytest.raises(SarvamTtsVoiceError):
            await pool.synthesize("en-IN", "One moment.")
    finally:
        await pool.aclose()
