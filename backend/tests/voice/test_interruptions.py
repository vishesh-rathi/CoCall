"""Giving way when someone speaks over the Agent (ticket 35): the state machine, driven by the
real speech detector's runs of voice over synthetic speech, and the words that decide."""

from collections.abc import Iterable
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.speech.detection import (
    DetectionTiming,
    SpeechDetector,
    SpeechPaused,
    SpeechResumed,
    SpeechStarted,
    SpeechVoiced,
)
from app.speech.model import (
    AudioChunk,
    SpeakingBegan,
    SpeakingPaused,
    SpeechHeard,
    VoicedFor,
    VoiceSignal,
)
from app.transcript.model import Participant
from app.voice.interruptions import (
    Interruption,
    InterruptionTiming,
    Phase,
    StopReason,
    is_backchannel,
    is_stop_request,
    takes_question_back,
)
from app.voice.page import Control
from tests.speech.audio import CHUNK_MS, MEETING_START, silence, speech

MEETING = uuid4()
RAVI = Participant(key="200", name="Ravi")
CHEN = Participant(key="300", name="Chen")


def heard_from(
    pcm: bytes, who: Participant = RAVI, start: datetime = MEETING_START
) -> list[VoiceSignal]:
    """What the listener is told of `pcm`, without text: the detector's runs, starts and
    pauses, as the speech pipeline turns them into signals."""
    detector = SpeechDetector(DetectionTiming(), voice=True)
    signals: list[VoiceSignal] = []
    step = CHUNK_MS * 32
    at = start
    for offset in range(0, len(pcm), step):
        for event in detector.feed(AudioChunk(who, at, pcm[offset : offset + step])):
            match event:
                case SpeechVoiced(since, voiced, over):
                    signals.append(VoicedFor(MEETING, who, since, voiced, over))
                case SpeechStarted(began, _) | SpeechResumed(began):
                    signals.append(SpeakingBegan(MEETING, who, began))
                case SpeechPaused(quiet_since):
                    signals.append(SpeakingPaused(MEETING, who, quiet_since))
                case _:
                    pass
        at += timedelta(milliseconds=CHUNK_MS)
    return signals


def text(
    said: str, seconds: float, who: Participant = RAVI, language: str = "hi-IN"
) -> SpeechHeard:
    return SpeechHeard(
        MEETING,
        who,
        said,
        language,
        MEETING_START,
        MEETING_START + timedelta(seconds=seconds),
        opens_utterance=True,
    )


def drive(interruption: Interruption, signals: Iterable[VoiceSignal]) -> list[Control]:
    controls: list[Control] = []
    for signal in signals:
        controls += interruption.hear(signal)
    return controls


def with_text(signals: list[VoiceSignal], heard: SpeechHeard) -> list[VoiceSignal]:
    """The text arrives before the pause it precedes, as the pipeline tells it."""
    pause = next(i for i, s in enumerate(signals) if isinstance(s, SpeakingPaused))
    return [*signals[:pause], heard, *signals[pause:]]


def test_a_cough_ducks_and_lifts_again_without_pausing() -> None:
    interruption = Interruption(InterruptionTiming())

    # webrtcvad hears ~90 ms more than was said, so 80 ms of sound is a 150 ms run.
    controls = drive(interruption, heard_from(speech(0.08, seed=1) + silence(0.5)))

    assert controls == [Control.DUCK, Control.UNDUCK]
    assert interruption.phase is Phase.PLAYING
    assert not interruption.interrupted


def test_a_backchannel_pauses_then_resumes_once_the_floor_is_free() -> None:
    interruption = Interruption(InterruptionTiming())
    said = heard_from(speech(0.45, seed=2) + silence(1.0))

    controls = drive(interruption, with_text(said, text("haan", 0.45)))

    assert controls == [Control.DUCK, Control.PAUSE]
    assert interruption.phase is Phase.RESUMING
    assert interruption.resumed() == [Control.RESUME]
    assert interruption.phase is Phase.PLAYING
    assert interruption.reason is None


@pytest.mark.parametrize(
    ("said", "language", "reason"),
    [
        ("ruko", "hi-IN", StopReason.STOP_REQUEST),
        ("बस", "hi-IN", StopReason.STOP_REQUEST),
        ("thank you", "en-IN", StopReason.STOP_REQUEST),
        ("நிறுத்து", "ta-IN", StopReason.STOP_REQUEST),
        ("Hey CoCall", "en-IN", StopReason.NEW_QUESTION),
        ("no no", "en-IN", StopReason.SPEECH),
    ],
)
def test_a_short_interruption_that_isnt_a_backchannel_stops_it_for_good(
    said: str, language: str, reason: StopReason
) -> None:
    interruption = Interruption(InterruptionTiming())
    signals = heard_from(speech(0.45, seed=3) + silence(1.0))

    controls = drive(interruption, with_text(signals, text(said, 0.45, language=language)))

    assert controls == [Control.DUCK, Control.PAUSE, Control.STOP]
    assert (interruption.phase, interruption.reason) == (Phase.STOPPED, reason)


def test_a_long_sound_only_pauses_it_until_its_text_tells_speech_from_noise() -> None:
    interruption = Interruption(InterruptionTiming())

    controls = drive(interruption, heard_from(speech(1.5, seed=4)))

    assert controls == [Control.DUCK, Control.PAUSE]
    assert interruption.phase is Phase.PAUSED
    assert interruption.hear(text("so the pricing", 1.5)) == [Control.STOP]
    assert interruption.reason is StopReason.SPEECH


def test_a_backchannel_drawn_out_past_its_limit_stops_it() -> None:
    interruption = Interruption(InterruptionTiming())
    signals = heard_from(speech(1.5, seed=12) + silence(1.0))

    drive(interruption, with_text(signals, text("haan haan haan", 1.5)))

    assert interruption.reason is StopReason.TOO_LONG


def test_it_is_paused_within_the_pause_mark_of_the_interrupter_starting() -> None:
    interruption = Interruption(InterruptionTiming())
    pause_after = InterruptionTiming().pause_after

    for signal in heard_from(speech(1.0, seed=5)):
        if Control.PAUSE in interruption.hear(signal):
            assert isinstance(signal, VoicedFor)
            assert signal.voiced - pause_after < timedelta(milliseconds=30)  # one frame
            break
    else:
        pytest.fail("never paused")


def test_after_a_stop_nothing_more_is_done() -> None:
    interruption = Interruption(InterruptionTiming())
    drive(interruption, [*heard_from(speech(1.5, seed=6)), text("haan", 1.5)])

    assert drive(interruption, heard_from(speech(0.5, seed=7))) == []
    assert interruption.resumed() == []
    assert interruption.stop(StopReason.MUTED) == []
    assert interruption.reason is StopReason.TOO_LONG


def test_carrying_on_after_a_backchannel_holds_the_pause() -> None:
    interruption = Interruption(InterruptionTiming())
    first = with_text(heard_from(speech(0.45, seed=8) + silence(1.0)), text("achha", 0.45))
    drive(interruption, first)
    assert interruption.phase is Phase.RESUMING

    later = MEETING_START + timedelta(seconds=1.45)
    drive(interruption, [SpeakingBegan(MEETING, RAVI, later)])

    assert interruption.phase is Phase.PAUSED


def test_everyone_who_spoke_over_it_must_have_only_backchannelled() -> None:
    interruption = Interruption(InterruptionTiming())
    ravi = with_text(heard_from(speech(0.45, seed=9) + silence(1.0)), text("hmm", 0.45))
    chen = with_text(
        heard_from(speech(0.45, seed=10) + silence(1.0), CHEN), text("wait", 0.45, CHEN, "en-IN")
    )

    drive(interruption, [s for pair in zip(ravi, chen, strict=False) for s in pair])

    assert interruption.reason is StopReason.STOP_REQUEST


def test_text_from_before_the_interruption_doesnt_count() -> None:
    interruption = Interruption(InterruptionTiming())
    start = MEETING_START + timedelta(seconds=5)
    signals = heard_from(speech(0.45, seed=11) + silence(1.0), start=start)
    earlier = text("so the pricing was this", 2.0)

    drive(interruption, [signals[0], signals[1], earlier, *signals[2:]])

    assert interruption.phase is Phase.RESUMING


@pytest.mark.parametrize(
    "said",
    ["haan", "Haan.", "hmm", "achha", "ok", "Okay, right.", "हाँ", "अच्छा", "ठीक है", "ஆமா",
     "হ্যাঁ", "சரி", "uh-huh", ""],
)  # fmt: skip
def test_backchannels(said: str) -> None:
    assert is_backchannel(said)


@pytest.mark.parametrize("said", ["haan but", "no", "wait", "ok so the price", "stop"])
def test_not_backchannels(said: str) -> None:
    assert not is_backchannel(said)


@pytest.mark.parametrize(
    "said",
    ["stop", "Stop.", "ruko", "ok ruko", "bas", "bas bas", "rehne do", "thank you", "got it",
     "chup", "रुको", "बस, धन्यवाद", "please stop", "CoCall stop", "stop please", "போதும்",
     "থামো", "ఆపు", "ಸಾಕು", "മതി", "રોકો", "ਰੁਕੋ", "ରୁହ"],
)  # fmt: skip
def test_stop_requests(said: str) -> None:
    assert is_stop_request(said)


@pytest.mark.parametrize(
    "said", ["", "ok", "haan", "stop the price increase", "what's the stop date", "ruko mat"]
)
def test_not_stop_requests(said: str) -> None:
    assert not is_stop_request(said)


@pytest.mark.parametrize("said", ["never mind", "stop, thank you", "ruko", "ठीक है, रहने दो"])
def test_taking_a_question_back(said: str) -> None:
    assert takes_question_back(said)


@pytest.mark.parametrize("said", ["thank you", "ok got it", "शुक्रिया", "ok", "stop the clock?"])
def test_thanks_take_nothing_back(said: str) -> None:
    assert not takes_question_back(said)
