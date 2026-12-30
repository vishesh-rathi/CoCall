"""Spoken answers end to end inside the backend: the model's stream, Bulbul (faked), the real
`VoicePages` and a fake page that reports what it plays, the floor, chat and the Transcript."""

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import replace

import anyio
import pytest

from app.bridge import CHAT_LIMIT
from app.core.chat import TOO_MANY_QUESTIONS
from app.core.rate_limit import RateLimiter
from app.voice.answer import (
    AGENT,
    ANSWERED_IN_CHAT,
    ANSWERED_IN_CHAT_WHILE_BUSY,
    AnswerTiming,
)
from app.voice.page import PageReport
from app.voice.phrases import WORDINGS, shaped
from tests.fakes.page_socket import FakePage
from tests.fakes.spoken_answers import Answering
from tests.fakes.synthesis import SAMPLES_PER_CHAR, FakeBulbul, Frame, clip_for, pcm_for
from tests.voice.rig import ASHA, MEETING, RAVI, TIMING, invocation, rig
from tests.waiting import until


async def test_a_question_is_answered_aloud_sentence_by_sentence_and_stored_as_the_agents() -> None:
    answering = Answering("Delivery is on the ", "fifth. Payment is ", "on receipt.")
    async with rig(answering) as r:
        await r.ask(language="en-IN")

    assert r.bulbul.spoken == ["Delivery is on the fifth.", "Payment is on receipt."]
    audio = r.page.audio_by_segment
    assert list(audio.values()) == [pcm_for(s) for s in r.bulbul.spoken]
    assert r.page.states == ["idle", "thinking", "speaking", "idle"]
    assert r.chat.messages == []
    [said] = r.recorded
    assert said.participant == AGENT
    assert said.by_agent
    assert said.text == "Delivery is on the fifth. Payment is on receipt."
    assert said.language == "en-IN"
    assert said.meeting_id == MEETING
    assert said.started_at <= said.ended_at
    assert answering.asked == [
        {"question": "what about delivery?", "asked_by": "Asha", "language": "en-IN"}
    ]


async def test_a_long_answer_in_chat_is_cut_at_a_sentence_and_keeps_why_it_is_there() -> None:
    sentences = [f"Item {n} ships on the fifth. " for n in range(40)]
    async with rig(Answering(*sentences), timing=replace(TIMING, max_chars=2_000)) as r:
        r.floor.began(RAVI.key)
        await r.ask()

    [message] = r.chat.messages
    assert len(message) <= CHAT_LIMIT
    assert message.endswith(f"fifth. {ANSWERED_IN_CHAT}")


async def test_the_answer_waits_for_the_floor_and_never_starts_over_someone() -> None:
    async with rig(Answering("On the fifth."), timing=replace(TIMING, floor_wait_s=30)) as r:
        r.floor.began(RAVI.key)
        asking = asyncio.create_task(r.ask())
        await anyio.wait_all_tasks_blocked()
        assert r.page.segments == []
        r.floor.paused(RAVI.key)
        await asyncio.wait_for(asking, 5)

    assert r.bulbul.spoken == ["On the fifth."]
    assert r.recorded[0].text == "On the fifth."


async def test_someone_keeping_the_floor_gets_the_answer_in_chat_instead() -> None:
    async with rig(Answering("Delivery is on the fifth. ", "Payment on receipt.")) as r:
        r.floor.began(RAVI.key)
        await r.ask()

    assert r.chat.messages == [
        f"To Asha: Delivery is on the fifth. Payment on receipt. {ANSWERED_IN_CHAT}"
    ]
    assert r.page.segments == []
    assert r.recorded == []


async def test_a_slow_answer_plays_nothing_before_it_no_one_moment_filler() -> None:
    async with rig(Answering("एक तारीख को।", delay_s=0.3)) as r:
        r.phrases.prepare("hi-IN")
        await until(lambda: r.phrases.searching("hi-IN") is not None)
        await r.ask(language="hi-IN")

    assert list(r.page.audio_by_segment.values()) == [pcm_for("एक तारीख को।")]
    assert r.recorded[0].text == "एक तारीख को।"
    assert r.recorded[0].language == "hi-IN"


async def test_when_the_model_fails_the_agent_apologises_aloud_and_posts_nothing() -> None:
    async with rig(Answering(fail_before=True)) as r:
        await r.ask(language="hi-IN")

    assert list(r.page.audio_by_segment.values()) == [shaped(clip_for(WORDINGS["hi-IN"].apology))]
    assert r.chat.messages == []
    assert r.recorded == []
    assert r.page.states[-1] == "idle"


async def test_when_bulbul_fails_before_any_audio_the_answer_goes_to_chat_after_an_apology() -> (
    None
):
    async with rig(
        Answering("Delivery is on the fifth."), bulbul=FakeBulbul(fail_opening=True)
    ) as r:
        await r.ask()

    assert list(r.page.audio_by_segment.values()) == [shaped(clip_for(WORDINGS["en-IN"].apology))]
    assert r.chat.messages == ["To Asha: Delivery is on the fifth."]
    assert r.recorded == []


async def test_when_bulbul_fails_mid_answer_the_rest_goes_to_chat() -> None:
    answering = Answering("One. ", "Two. ", "Three.")
    async with rig(answering, bulbul=FakeBulbul(fail_on_segment=2)) as r:
        await r.ask()

    assert r.bulbul.spoken == ["One."]
    assert r.chat.messages == ["To Asha: Two. Three."]
    assert r.recorded[0].text == "One."


async def test_when_bulbul_fails_on_the_first_sentence_the_agent_apologises_too() -> None:
    async with rig(Answering("One. ", "Two."), bulbul=FakeBulbul(fail_on_segment=1)) as r:
        await r.ask()

    assert list(r.page.audio_by_segment.values()) == [shaped(clip_for(WORDINGS["en-IN"].apology))]
    assert r.chat.messages == ["To Asha: One. Two."]
    assert r.recorded == []


async def test_when_the_model_breaks_off_what_was_written_is_still_said() -> None:
    async with rig(Answering("Delivery is on the fifth. ", "And", fail_after=1)) as r:
        await r.ask()

    assert r.bulbul.spoken == ["Delivery is on the fifth."]
    assert r.recorded[0].text == "Delivery is on the fifth."


async def test_the_transcript_holds_only_what_was_heard_trimmed_to_the_word() -> None:
    sentence = "one two three four five six seven eight nine ten."
    half = len(sentence) * SAMPLES_PER_CHAR // 2
    async with rig(Answering(sentence), page=FakePage(stop_after=half)) as r:
        await r.ask()

    assert r.recorded[0].text == "one two three four five"


async def test_a_page_that_never_reports_stores_nothing_and_still_goes_back_to_idle() -> None:
    async with rig(Answering("Hi."), page=FakePage(silent=True)) as r:
        await r.ask()

    assert r.recorded == []
    assert r.page.states[-1] == "idle"


async def test_one_answer_is_spoken_at_a_time_and_the_next_follows_it() -> None:
    # Both answers take a while to come, so both questions are being answered at once.
    answering = Answering("One sentence. ", "Another sentence.", delay_s=0.05)
    async with rig(answering) as r:
        await asyncio.gather(r.ask("first?"), r.ask("second?", who=RAVI))

    assert r.bulbul.spoken == [
        "Asha, One sentence.",
        "Another sentence.",
        "Ravi, One sentence.",
        "Another sentence.",
    ]
    assert r.page.states == ["idle", "thinking", "speaking", "idle", "thinking", "speaking", "idle"]
    numbers = [n for n, _ in r.page.segments]
    assert numbers == sorted(numbers)
    assert len(r.recorded) == 2


async def test_a_question_queued_too_long_behind_another_is_answered_in_chat() -> None:
    timing = AnswerTiming(
        max_chars=400,
        floor_gap_s=0.0,
        floor_wait_s=0.5,
        queue_max_s=0.05,
    )
    async with rig(Answering("Slow.", delay_s=0.2), timing=timing) as r:
        await asyncio.gather(r.ask("first?"), r.ask("second?", who=RAVI))

    assert len(r.recorded) == 1
    assert r.chat.messages == [f"To Ravi: Slow. {ANSWERED_IN_CHAT_WHILE_BUSY}"]


async def test_answers_to_several_people_at_once_say_whose_they_are() -> None:
    async with rig(Answering("On the fifth. ", "By road.", delay_s=0.05)) as r:
        await asyncio.gather(r.ask("first?"), r.ask("second?", who=RAVI))
        await r.ask("third?")

    assert [u.text for u in r.recorded] == [
        "Asha, On the fifth. By road.",
        "Ravi, On the fifth. By road.",
        "On the fifth. By road.",
    ]


async def test_one_persons_own_questions_in_a_row_need_no_name() -> None:
    async with rig(Answering("On the fifth.", delay_s=0.05)) as r:
        await asyncio.gather(r.ask("first?"), r.ask("second?"))

    assert [u.text for u in r.recorded] == ["On the fifth."] * 2


async def test_over_the_meetings_limit_shared_with_chat_the_agent_stays_silent() -> None:
    limiter = RateLimiter(1, 60)
    assert limiter.try_acquire(MEETING)  # a chat Invocation took the last one
    async with rig(Answering("On the fifth."), per_meeting=limiter) as r:
        await r.ask()

    assert r.page.segments == []
    assert r.bulbul.spoken == []


async def test_a_meeting_over_its_limit_is_told_so_in_chat_once_a_while() -> None:
    limiter = RateLimiter(1, 60)
    assert limiter.try_acquire(MEETING)
    async with rig(
        Answering("On the fifth."), per_meeting=limiter, notices=RateLimiter(1, 60)
    ) as r:
        await r.ask()
        await r.ask("and payment?", who=RAVI)

    assert r.bulbul.spoken == []
    assert r.chat.messages == [TOO_MANY_QUESTIONS]


async def test_a_question_taken_back_before_its_answer_is_heard_is_never_answered() -> None:
    async with rig(Answering("On the fifth.", delay_s=0.1)) as r:
        first = asyncio.create_task(r.ask("first?"))
        second = asyncio.create_task(r.ask("second?", who=RAVI))
        await asyncio.sleep(0.02)
        assert r.voice.withdraw(MEETING, ASHA)
        await asyncio.gather(first, second)
        assert not r.voice.withdraw(MEETING, ASHA)

    assert len(r.recorded) == 1  # Ravi's, which nobody took back
    assert r.chat.messages == []


async def test_a_question_that_went_on_counts_once_and_gets_one_answer() -> None:
    answering = Answering("On the fifth.", delay_s=0.1)
    async with rig(answering, per_meeting=RateLimiter(1, 60)) as r:
        first = asyncio.create_task(r.ask("can you tell me"))
        await asyncio.sleep(0.02)
        whole = replace(invocation("can you tell me the delivery date?"), continues=True)
        await r.voice.handle(whole)
        await first

    assert answering.asked[-1]["question"] == "can you tell me the delivery date?"
    assert len(r.recorded) == 1


async def test_a_page_coming_up_warms_a_voice_and_its_phrases() -> None:
    async with rig(Answering(), phrases_ready=False) as r:
        await r.voice.on_report(MEETING, PageReport("ready"))
        await until(lambda: r.phrases.searching("en-IN") is not None)
        await until(lambda: r.phrases.searching("hi-IN") is not None)

    assert r.bulbul.warm == [None]
    assert r.phrases.searching("hi-IN") is not None


async def test_forgetting_a_meeting_releases_its_voices() -> None:
    async with rig(Answering()) as r:
        await r.lifetimes.over(MEETING)

    assert r.bulbul.released == [MEETING]


async def test_a_question_arriving_after_the_meeting_is_over_warms_no_voice() -> None:
    async with rig(Answering("Late.")) as r:
        await r.lifetimes.over(MEETING)
        await r.ask("one more thing?")

    assert r.bulbul.spoken == []
    assert r.bulbul.released == [MEETING]


async def test_answers_are_logged_with_timings_never_their_words(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    async with rig(Answering("Secret delivery date.")) as r:
        await r.ask("what is the secret?")

    assert "first audio" in caplog.text
    assert "Secret delivery" not in caplog.text
    assert "what is the secret" not in caplog.text


async def test_an_answer_that_searches_the_web_says_so_first_and_never_records_it() -> None:
    answering = Answering("The repo rate is five and a quarter per cent.", searching_s=0.05)
    async with rig(answering) as r:
        await r.ask()

    looking, answer = r.page.audio_by_segment.values()
    assert looking == shaped(clip_for(WORDINGS["en-IN"].searching))
    assert answer == pcm_for("The repo rate is five and a quarter per cent.")
    assert [u.text for u in r.recorded] == ["The repo rate is five and a quarter per cent."]


async def test_the_first_answer_heard_ends_with_the_ai_reminder_once_per_meeting() -> None:
    async with rig(Answering("On the fifth."), disclaimer=True) as r:
        await r.ask()
        await r.ask("and payment?")

    assert list(r.page.audio_by_segment.values()) == [
        pcm_for("On the fifth."),
        shaped(clip_for(WORDINGS["en-IN"].disclaimer)),
        pcm_for("On the fifth."),
    ]
    # The reminder is never part of the Transcript.
    assert [u.text for u in r.recorded] == ["On the fifth.", "On the fifth."]


async def test_someone_taking_the_floor_while_synthesis_starts_gets_chat() -> None:
    started, release = asyncio.Event(), asyncio.Event()

    class Delayed(FakeBulbul):
        async def speak(self, segment_id: str, text: str) -> AsyncIterator[Frame]:
            started.set()
            await release.wait()
            yield Frame(pcm_for(text))

    async with rig(Answering("On Friday."), bulbul=Delayed()) as r:
        asking = asyncio.create_task(r.ask())
        await started.wait()
        await anyio.wait_all_tasks_blocked()
        r.floor.began(RAVI.key)
        release.set()
        await asyncio.wait_for(asking, 5)

    assert not r.page.segments
    assert r.chat.messages == [f"To Asha: On Friday. {ANSWERED_IN_CHAT}"]


async def test_a_truncated_audio_stream_does_not_record_an_unsaid_commitment() -> None:
    class Broken(FakeBulbul):
        async def speak(self, segment_id: str, text: str) -> AsyncIterator[Frame]:
            yield Frame(pcm_for("We"))
            raise RuntimeError("stream lost")

    async with rig(Answering("We agree to Friday."), bulbul=Broken()) as r:
        await r.ask()
    assert r.chat.messages == ["To Asha: We agree to Friday."]
    assert not r.recorded


async def test_muting_drops_the_queued_spoken_answer_even_if_unmuted_before_it_reaches_chat() -> (
    None
):
    answering = Answering("Private answer.", delay_s=0.25)
    async with rig(answering, timing=replace(TIMING, queue_max_s=0.02)) as r:
        first = asyncio.create_task(r.ask("first?"))
        await anyio.wait_all_tasks_blocked()
        second = asyncio.create_task(r.ask("second?"))
        await until(lambda: len(answering.asked) == 2)
        await r.voice.mute(MEETING, True)
        await r.voice.mute(MEETING, False)
        await asyncio.gather(first, second)

    assert r.chat.messages == []
    assert not r.recorded
