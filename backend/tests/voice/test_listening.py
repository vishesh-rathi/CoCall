"""The listener's states, fed the signals the speech pipeline tells it, timed on its clock."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.lifetimes import MeetingLifetimes
from app.core.rate_limit import RateLimiter
from app.speech import SpeakingBegan, SpeakingPaused, SpeechHeard, SpeechListener, VoicedFor
from app.transcript.model import MeetingId, Participant
from app.voice import Listening, VoiceInvocation, VoiceListening, VoiceTiming

MEETING = uuid4()
ASHA = Participant("1", "Asha")
RAVI = Participant("2", "Ravi")
GUEST_NAMED_COCALL = Participant("9", "CoCall")
T0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
TIMING = VoiceTiming(question_max=timedelta(seconds=20), listen_window=timedelta(seconds=0.3))
PER_SENDER = 3


def per_sender() -> RateLimiter:
    return RateLimiter(PER_SENDER, 60.0)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def heard(
    text: str,
    start: float,
    end: float,
    *,
    who: Participant = ASHA,
    opens: bool = True,
    language: str | None = "hi-IN",
) -> SpeechHeard:
    return SpeechHeard(MEETING, who, text, language, at(start), at(end), opens)


def paused(seconds: float, who: Participant = ASHA) -> SpeakingPaused:
    return SpeakingPaused(MEETING, who, at(seconds))


def began(seconds: float, who: Participant = ASHA) -> SpeakingBegan:
    return SpeakingBegan(MEETING, who, at(seconds))


class Recorded:
    def __init__(self) -> None:
        self.invocations: list[VoiceInvocation] = []
        self.listening: list[Listening] = []
        self.voice_on = True

    async def is_voice_on(self, _meeting_id: MeetingId) -> bool:
        return self.voice_on


async def listener(recorded: Recorded, timing: VoiceTiming = TIMING) -> SpeechListener:
    voice = VoiceListening(
        voice_on=recorded.is_voice_on,
        per_sender=per_sender(),
        on_invocation=recorded.invocations.append,
        on_listening=recorded.listening.append,
        timing=timing,
        lifetimes=MeetingLifetimes(),
    )
    meeting = await voice.listen(MEETING)
    assert meeting is not None
    return meeting


async def test_a_meeting_with_voice_off_has_no_listener() -> None:
    recorded = Recorded()
    recorded.voice_on = False
    voice = VoiceListening(
        voice_on=recorded.is_voice_on,
        per_sender=per_sender(),
        on_invocation=recorded.invocations.append,
        lifetimes=MeetingLifetimes(),
    )

    assert await voice.listen(MEETING) is None


async def test_the_question_ends_at_the_first_pause_after_it() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(began(0))
    ears.hear(heard("CoCall, pricing kya", 0, 1.2))
    ears.hear(began(1.8))
    ears.hear(heard("bola tha?", 1.8, 2.5, opens=False))
    assert recorded.invocations == []
    ears.hear(paused(2.5))

    assert recorded.invocations == [
        VoiceInvocation(MEETING, ASHA, "pricing kya bola tha?", "hi-IN", at(2.5))
    ]
    assert recorded.listening == []


async def test_hindi_tagged_as_english_is_asked_in_hindi_whatever_wake_phrase_ends_it() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(began(0))
    ears.hear(heard("Hey CoCall, kya tum Hindi mein", 0, 1.2, language="en-IN"))
    ears.hear(began(1.8))
    ears.hear(heard("baat kar sakte ho?", 1.8, 2.5, opens=False, language="en-IN"))
    ears.hear(heard("CoCall.", 2.6, 3.0, opens=False, language="en-IN"))
    ears.hear(paused(3.0))

    [invocation] = recorded.invocations
    assert invocation.language == "hi-IN"


async def test_speech_without_the_wake_phrase_is_not_an_invocation() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("We use", 0, 0.6))
    ears.hear(heard("CoCall, for this.", 1.2, 2.0, opens=False))
    ears.hear(paused(2.0))
    ears.hear(heard("Pricing theek hai.", 5, 6))
    ears.hear(paused(6))

    assert recorded.invocations == []


async def test_a_new_sentence_in_a_later_piece_can_start_with_the_wake_phrase() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("Theek hai.", 0, 0.6))
    ears.hear(heard("CoCall, timeline?", 1.2, 2.0, opens=False))
    ears.hear(paused(2.0))

    assert [i.question for i in recorded.invocations] == ["timeline?"]


async def test_the_wake_phrase_alone_then_a_pause_listens_for_the_question() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("Hey CoCall", 0, 0.8))
    ears.hear(paused(0.8))
    assert recorded.listening == [Listening(MEETING, ASHA, listening=True)]

    ears.hear(began(1.0))
    ears.hear(heard("Discount kitna tha?", 1.0, 2.0, opens=False))
    ears.hear(paused(2.0))

    assert [i.question for i in recorded.invocations] == ["Discount kitna tha?"]
    assert recorded.listening[-1] == Listening(MEETING, ASHA, listening=False)


async def test_a_bare_name_saaras_adds_on_a_quiet_tail_wakes_nothing() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("Aap apni raay de sakte ho? को कॉल।", 0, 2.0))
    ears.hear(paused(2.0))
    ears.hear(heard("Pricing pe baat karte hain.", 3.0, 4.5))
    ears.hear(heard("CoCall.", 4.6, 5.0, opens=False))
    ears.hear(paused(5.0))
    ears.hear(began(5.1))
    ears.hear(heard("Discount kitna tha?", 5.1, 6.0, opens=False))
    ears.hear(paused(6.0))

    assert recorded.listening == []
    assert recorded.invocations == []


async def test_the_name_alone_opening_an_utterance_still_listens_for_the_question() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("CoCall.", 0, 0.6))
    ears.hear(paused(0.6))
    ears.hear(began(0.8))
    ears.hear(heard("Discount kitna tha?", 0.8, 1.8, opens=False))
    ears.hear(paused(1.8))

    assert recorded.listening[0] == Listening(MEETING, ASHA, listening=True)
    assert [i.question for i in recorded.invocations] == ["Discount kitna tha?"]


async def test_silence_past_the_listening_window_drops_back_to_idle() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("Hey CoCall", 0, 0.8))
    ears.hear(paused(0.8))
    await asyncio.sleep(TIMING.listen_window.total_seconds() + 0.1)

    assert recorded.listening == [
        Listening(MEETING, ASHA, listening=True),
        Listening(MEETING, ASHA, listening=False),
    ]
    ears.hear(heard("Pricing theek hai.", 5, 6))
    ears.hear(paused(6))
    assert recorded.invocations == []


async def test_speech_begun_within_the_window_is_the_question_even_if_heard_after_it() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("Hey CoCall", 0, 0.8))
    ears.hear(paused(0.8))
    ears.hear(began(1.0))
    await asyncio.sleep(TIMING.listen_window.total_seconds() + 0.1)
    ears.hear(heard("Rollout kab hai?", 1.0, 2.0, opens=False))
    ears.hear(paused(2.0))

    assert [i.question for i in recorded.invocations] == ["Rollout kab hai?"]


async def test_another_participant_does_not_answer_someone_elses_wake_phrase() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("Hey CoCall", 0, 0.8))
    ears.hear(paused(0.8))
    ears.hear(heard("Pricing kya hai?", 0.9, 1.5, who=RAVI))
    ears.hear(paused(1.5, who=RAVI))

    assert recorded.invocations == []


async def test_a_question_is_cut_off_at_the_longest_allowed() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("Hey CoCall, pehle pricing", 0, 8))
    ears.hear(heard("phir rollout phir", 8, 16, opens=False))
    ears.hear(heard("support ke baare mein", 16, 21, opens=False))

    [invocation] = recorded.invocations
    assert invocation.question == "pehle pricing phir rollout phir support ke baare mein"
    assert invocation.ended_at == at(21)


async def test_a_guest_who_calls_themselves_cocall_is_heard_like_anyone() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("CoCall, pricing kya hai?", 0, 1, who=GUEST_NAMED_COCALL))
    ears.hear(paused(1, who=GUEST_NAMED_COCALL))

    [invocation] = recorded.invocations
    assert invocation.participant == GUEST_NAMED_COCALL


async def test_a_participant_over_the_per_sender_limit_is_ignored() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    for n in range(PER_SENDER + 1):
        ears.hear(heard(f"CoCall, sawaal {n}?", 2 * n, 2 * n + 1))
        ears.hear(paused(2 * n + 1))
    ears.hear(heard("CoCall, mera sawaal?", 0, 1, who=RAVI))
    ears.hear(paused(1, who=RAVI))

    asked = [(i.participant, i.question) for i in recorded.invocations]
    assert asked == [
        (ASHA, "sawaal 0?"),
        (ASHA, "sawaal 1?"),
        (ASHA, "sawaal 2?"),
        (RAVI, "mera sawaal?"),
    ]


async def test_stopping_drops_back_to_idle_at_once_and_cancels_the_listening_window() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(heard("Hey CoCall", 0, 0.8))
    ears.hear(paused(0.8))
    ears.stop()
    listened = [
        Listening(MEETING, ASHA, listening=True),
        Listening(MEETING, ASHA, listening=False),
    ]
    assert recorded.listening == listened
    await asyncio.sleep(TIMING.listen_window.total_seconds() + 0.1)

    assert recorded.listening == listened


async def test_the_meetings_floor_follows_who_is_speaking_and_ends_with_the_audio() -> None:
    recorded = Recorded()
    voice = VoiceListening(
        voice_on=recorded.is_voice_on,
        per_sender=per_sender(),
        on_invocation=recorded.invocations.append,
        timing=TIMING,
        lifetimes=MeetingLifetimes(),
    )
    hearing = await voice.listen(MEETING)
    assert hearing is not None
    floor = voice.floor(MEETING)

    hearing.hear(began(0))
    hearing.hear(began(0.5, who=RAVI))
    hearing.hear(paused(1))
    assert floor.held
    hearing.hear(paused(1.2, who=RAVI))
    assert not floor.held
    hearing.hear(began(2, who=GUEST_NAMED_COCALL))
    assert floor.held
    hearing.hear(paused(2.5, who=GUEST_NAMED_COCALL))
    assert not floor.held
    hearing.hear(began(3))
    hearing.stop()
    assert not floor.held


# Interruptions (ticket 35): everyone's signals are handed on; "CoCall, stop" asks nothing.


async def test_every_participants_signals_are_handed_on() -> None:
    overheard: list[object] = []
    voice = VoiceListening(
        voice_on=Recorded().is_voice_on,
        per_sender=per_sender(),
        on_invocation=lambda _i: None,
        overheard=overheard.append,
        timing=TIMING,
        lifetimes=MeetingLifetimes(),
    )
    ears = await voice.listen(MEETING)
    assert ears is not None
    run = VoicedFor(MEETING, RAVI, at(0), timedelta(milliseconds=90))

    signals = [run, began(0, RAVI), heard("haan", 0, 0.4, who=RAVI), began(1, GUEST_NAMED_COCALL)]
    for signal in signals:
        ears.hear(signal)

    assert overheard == signals


async def test_a_run_of_voice_never_touches_the_question_or_the_floor() -> None:
    recorded = Recorded()
    voice = VoiceListening(
        voice_on=recorded.is_voice_on,
        per_sender=per_sender(),
        on_invocation=recorded.invocations.append,
        timing=TIMING,
        lifetimes=MeetingLifetimes(),
    )
    ears = await voice.listen(MEETING)
    assert ears is not None

    ears.hear(VoicedFor(MEETING, RAVI, at(0), timedelta(milliseconds=900)))

    assert not voice.floor(MEETING).held
    assert recorded.invocations == []


@pytest.mark.parametrize("said", ["CoCall, stop.", "Hey CoCall, ruko", "कोकॉल, बस करो"])
async def test_asking_the_agent_to_stop_is_not_a_question(said: str) -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(began(0))
    ears.hear(heard(said, 0, 1.0))
    ears.hear(paused(1.0))

    assert recorded.invocations == []


async def test_a_failing_handler_never_stops_the_wake_phrase() -> None:
    recorded = Recorded()

    def explode(_signal: object) -> None:
        raise RuntimeError("boom")

    voice = VoiceListening(
        voice_on=recorded.is_voice_on,
        per_sender=per_sender(),
        on_invocation=recorded.invocations.append,
        overheard=explode,
        timing=TIMING,
        lifetimes=MeetingLifetimes(),
    )
    ears = await voice.listen(MEETING)
    assert ears is not None

    ears.hear(began(0))
    ears.hear(heard("CoCall, pricing?", 0, 1.0))
    ears.hear(paused(1.0))

    assert len(recorded.invocations) == 1


async def test_an_older_connection_winding_down_leaves_the_floor_to_the_newer_one() -> None:
    """RL-05: Recall reconnected; the older connection's last pause and its end mustn't free
    the floor while Asha goes on speaking on the newer one."""
    voice = VoiceListening(
        voice_on=Recorded().is_voice_on,
        on_invocation=lambda _i: None,
        per_sender=per_sender(),
        lifetimes=MeetingLifetimes(),
    )
    older = await voice.listen(MEETING)
    newer = await voice.listen(MEETING)
    assert older is not None and newer is not None
    older.hear(SpeakingBegan(MEETING, ASHA, at(0)))
    newer.hear(SpeakingBegan(MEETING, ASHA, at(1)))

    older.hear(SpeakingPaused(MEETING, ASHA, at(1)))
    older.stop()

    assert voice.floor(MEETING).held
    newer.hear(SpeakingPaused(MEETING, ASHA, at(3)))
    assert not voice.floor(MEETING).held


async def test_someone_lost_mid_question_is_not_answered_half_heard() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(began(0))
    ears.hear(heard("CoCall, pricing kya", 0, 1.2))
    ears.lost(ASHA)
    ears.hear(paused(2.5))

    assert recorded.invocations == []


async def test_two_people_asking_at_once_are_each_heard_in_full() -> None:
    recorded = Recorded()
    ears = await listener(recorded)

    ears.hear(began(0))
    ears.hear(began(0.2, who=RAVI))
    ears.hear(heard("CoCall, pricing kya", 0, 1.2))
    ears.hear(heard("Hey CoCall, rollout", 0.2, 1.3, who=RAVI))
    ears.hear(heard("bola tha?", 1.4, 2.0, opens=False))
    ears.hear(heard("kab hai?", 1.5, 2.2, opens=False, who=RAVI))
    ears.hear(paused(2.2, who=RAVI))
    ears.hear(paused(2.0))

    asked = {(i.participant, i.question) for i in recorded.invocations}
    assert asked == {(ASHA, "pricing kya bola tha?"), (RAVI, "rollout kab hai?")}


async def test_one_listener_ending_doesnt_end_anothers() -> None:
    recorded = Recorded()
    ears = await listener(recorded, replace(TIMING, listen_window=timedelta(seconds=5)))

    ears.hear(heard("Hey CoCall", 0, 0.8))
    ears.hear(paused(0.8))
    ears.hear(heard("Hey CoCall", 0.5, 1.0, who=RAVI))
    ears.hear(paused(1.0, who=RAVI))
    ears.hear(heard("Rollout kab hai?", 1.2, 2.0, who=RAVI))
    ears.hear(paused(2.0, who=RAVI))

    assert [i.participant for i in recorded.invocations] == [RAVI]
    assert recorded.listening == [
        Listening(MEETING, ASHA, listening=True),
        Listening(MEETING, RAVI, listening=True),
        Listening(MEETING, RAVI, listening=False),
    ]
    ears.hear(heard("Pricing kya hai?", 2.1, 2.8))
    ears.hear(paused(2.8))
    assert [(i.participant, i.question) for i in recorded.invocations] == [
        (RAVI, "Rollout kab hai?"),
        (ASHA, "Pricing kya hai?"),
    ]
