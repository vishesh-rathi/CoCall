"""SpeechDetector's rules, frame by frame, with the VAD replaced at its library boundary.

webrtcvad itself keeps calling a few frames voiced after speech stops, so the exact thresholds
are only testable with a VAD that hears exactly what it is given: any non-zero byte is voice.
"""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import pytest

from app.speech import detection
from app.speech.detection import (
    FRAME_BYTES,
    FRAME_MS,
    DetectionTiming,
    SpeechAudio,
    SpeechDetector,
    SpeechEnded,
    SpeechEvent,
    SpeechGap,
    SpeechPaused,
    SpeechResumed,
    SpeechSplit,
    SpeechStarted,
    SpeechVoiced,
)
from app.speech.model import AudioChunk
from app.transcript.model import Participant

TURN_PAUSE = DetectionTiming().turn_pause
LONG_UTTERANCE = DetectionTiming().long_utterance
SENTENCE_PAUSE = DetectionTiming().sentence_pause
MAX_UTTERANCE = DetectionTiming().max_utterance
MAX_PIECE = DetectionTiming().max_piece
PIECE_PAUSES = DetectionTiming().piece_pauses
VOICE_PIECE_PAUSE = DetectionTiming().voice_piece_pause
QUESTION_PAUSE = DetectionTiming().question_pause

ASHA = Participant("1", "Asha")
T0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
FRAME = timedelta(milliseconds=FRAME_MS)
VOICE = b"\x01" * FRAME_BYTES
QUIET = bytes(FRAME_BYTES)


class ExactVad:
    def __init__(self, _aggressiveness: int) -> None:
        pass

    def is_speech(self, pcm: bytes, _sample_rate: int) -> bool:
        return any(pcm)


@pytest.fixture(autouse=True)
def exact_vad(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detection.webrtcvad, "Vad", ExactVad)


def frames(pattern: str) -> bytes:
    """`v` a voiced frame, `.` a quiet one."""
    return b"".join(VOICE if c == "v" else QUIET for c in pattern)


def at(frame: int) -> datetime:
    return T0 + frame * FRAME


def feed(
    detector: SpeechDetector, pcm: bytes, start_frame: int = 0, chunk_bytes: int = FRAME_BYTES
) -> list[SpeechEvent]:
    events: list[SpeechEvent] = []
    for offset in range(0, len(pcm), chunk_bytes):
        captured_at = at(start_frame) + timedelta(seconds=offset / 32_000)
        chunk = AudioChunk(ASHA, captured_at, pcm[offset : offset + chunk_bytes])
        events.extend(detector.feed(chunk))
    return events


def kinds(events: Iterable[SpeechEvent]) -> list[str]:
    """Utterance events; runs of voice (`SpeechVoiced`) are their own stream."""
    return [type(e).__name__ for e in events if not isinstance(e, SpeechAudio | SpeechVoiced)]


def pause_frames(pause: timedelta) -> int:
    return -(-pause // FRAME)  # frames needed to cover `pause`, rounded up


def test_silence_is_never_speech() -> None:
    assert feed(SpeechDetector(), frames("." * 200)) == []


@pytest.mark.parametrize(
    ("pattern", "starts"),
    [
        ("vvvvv.....", False),
        ("vvvvvv", True),
        ("vv.vv.vv", True),
        ("v.v.v.v.v.v.v.v.v.v", False),
        ("v.v.v.v.v...", False),
        ("vvv" + "." * 7 + "vvv", False),
    ],
)
def test_speech_starts_once_six_of_the_last_ten_frames_are_voiced(
    pattern: str, starts: bool
) -> None:
    assert ("SpeechStarted" in kinds(feed(SpeechDetector(), frames(pattern)))) is starts


def test_speech_starts_at_the_first_voiced_frame_of_the_window_with_its_pre_roll() -> None:
    detector = SpeechDetector()

    events = feed(detector, frames("." * 30 + "v.vvvvv"))

    [started] = [e for e in events if isinstance(e, SpeechStarted)]
    assert started.at == at(30)
    assert started.pre_roll == frames("." * 13 + "v.vvvvv")
    assert len(started.pre_roll) == 20 * FRAME_BYTES


def test_an_utterance_ends_after_the_turn_pause_at_the_end_of_its_last_voiced_frame() -> None:
    detector = SpeechDetector()
    pause = pause_frames(TURN_PAUSE)

    almost = feed(detector, frames("vvvvvvvvvv" + "." * (pause - 1)))
    ended = feed(detector, frames("."), start_frame=10 + pause - 1)

    assert kinds(almost) == ["SpeechStarted"]
    assert ended[-1] == SpeechEnded(at(10))
    assert not detector.speaking


def test_a_pause_shorter_than_the_turn_pause_keeps_one_utterance() -> None:
    pause = pause_frames(TURN_PAUSE) - 2

    events = feed(SpeechDetector(), frames("v" * 10 + "." * pause + "v" * 10))

    assert kinds(events) == ["SpeechStarted"]


def test_all_audio_from_start_to_end_reaches_the_utterance_in_order() -> None:
    detector = SpeechDetector()
    pcm = frames("..vvvvvv.vv" + "." * pause_frames(TURN_PAUSE))

    events = feed(detector, pcm)

    [started] = [e for e in events if isinstance(e, SpeechStarted)]
    audio = started.pre_roll + b"".join(e.pcm for e in events if isinstance(e, SpeechAudio))
    assert audio == pcm


def test_past_twenty_seconds_a_pause_between_sentences_ends_the_utterance() -> None:
    long = pause_frames(LONG_UTTERANCE)
    # Short gaps keep pieces splitting at word gaps, as real speech does.
    speech = frames(("v" * 99 + ".") * (long // 100) + "v" * (long % 100))
    detector = SpeechDetector()

    events = feed(detector, speech + frames("." * pause_frames(SENTENCE_PAUSE)))

    assert kinds(events)[-1] == "SpeechEnded" and kinds(events).count("SpeechEnded") == 1
    assert events[-1] == SpeechEnded(at(long))


def test_before_twenty_seconds_a_pause_between_sentences_does_not_end_it() -> None:
    almost_long = frames("v" * (pause_frames(LONG_UTTERANCE) - 50))

    events = feed(SpeechDetector(), almost_long + frames("." * pause_frames(SENTENCE_PAUSE)))

    assert "SpeechEnded" not in kinds(events)


def test_a_piece_splits_at_a_breath_once_eight_seconds_long_without_ending_the_utterance() -> None:
    [(eight, breath), _] = PIECE_PAUSES
    before = frames("v" * (eight // FRAME) + "." * pause_frames(breath))

    events = feed(SpeechDetector(), before + frames("v" * 10))

    assert kinds(events) == ["SpeechStarted", "SpeechSplit", "SpeechGap"]
    [split] = [e for e in events if isinstance(e, SpeechSplit)]
    assert split == SpeechSplit(at(eight // FRAME))  # where the words ended, not the breath


def test_speech_after_a_cut_tells_the_whole_pause_where_it_fell_once_it_is_known() -> None:
    [(eight, breath), _] = PIECE_PAUSES
    pause = pause_frames(breath) + 15  # past the breath that cut the piece

    events = feed(SpeechDetector(), frames("v" * (eight // FRAME) + "." * pause + "v" * 10))

    assert [e for e in events if isinstance(e, SpeechGap)] == [SpeechGap(pause * FRAME)]


def test_a_cut_mid_word_at_the_piece_limit_is_no_pause() -> None:
    events = feed(SpeechDetector(), frames("v" * (MAX_PIECE // FRAME + 10)))

    assert [e for e in events if isinstance(e, SpeechGap)] == [SpeechGap(timedelta())]


def test_a_piece_splits_at_any_gap_between_words_once_twelve_seconds_long() -> None:
    _, (twelve, _) = PIECE_PAUSES
    # Words with one-frame gaps, which only split a piece past twelve seconds.
    words = frames(("v" * 9 + ".") * (twelve // FRAME // 10 + 1))

    events = feed(SpeechDetector(), words)

    [split] = [e for e in events if isinstance(e, SpeechSplit)]
    assert split == SpeechSplit(at(twelve // FRAME - 1))  # the start of the first gap past it


def test_speech_without_a_gap_splits_into_pieces_at_the_limit_and_stays_one_utterance() -> None:
    limit = MAX_PIECE // FRAME
    pcm = frames("v" * (2 * limit + 10))

    events = feed(SpeechDetector(), pcm)

    assert kinds(events) == [
        "SpeechStarted",
        "SpeechSplit",
        "SpeechGap",
        "SpeechSplit",
        "SpeechGap",
    ]
    assert [e.at for e in events if isinstance(e, SpeechSplit)] == [at(limit), at(2 * limit)]
    [started] = [e for e in events if isinstance(e, SpeechStarted)]
    audio = started.pre_roll + b"".join(e.pcm for e in events if isinstance(e, SpeechAudio))
    assert audio == pcm


def test_speech_that_never_pauses_ends_an_utterance_at_the_limit_and_carries_on() -> None:
    limit = MAX_UTTERANCE // FRAME

    events = feed(SpeechDetector(), frames("v" * (limit + 10)))

    boundaries = [e for e in events if not isinstance(e, SpeechAudio | SpeechSplit | SpeechGap)]
    assert boundaries[1:] == [SpeechEnded(at(limit)), SpeechStarted(at(limit), b"")]


def test_a_gap_in_delivery_counts_as_silence() -> None:
    detector = SpeechDetector()
    feed(detector, frames("v" * 10))
    after_gap = 10 + pause_frames(TURN_PAUSE) + 5

    events = feed(detector, frames("."), start_frame=after_gap)

    assert events == [SpeechEnded(at(10))]


def test_speech_right_after_a_gap_starts_a_new_utterance_without_the_old_audio() -> None:
    detector = SpeechDetector()
    feed(detector, frames("v" * 10))
    after_gap = 10 + pause_frames(TURN_PAUSE) + 5

    events = feed(detector, frames("v" * 6), start_frame=after_gap)

    assert kinds(events) == ["SpeechEnded", "SpeechStarted"]
    started = events[1]
    assert isinstance(started, SpeechStarted)
    assert started.at == at(after_gap)
    assert started.pre_roll == frames("v" * 6)


def test_cutting_ends_an_utterance_in_progress_and_nothing_otherwise() -> None:
    detector = SpeechDetector()
    assert list(detector.cut()) == []
    feed(detector, frames("v" * 8 + ".."))

    assert list(detector.cut()) == [SpeechEnded(at(8))]
    assert list(detector.cut()) == []
    assert not detector.speaking


@pytest.mark.parametrize("chunk_bytes", [1, 7, 640, FRAME_BYTES + 1, 5 * FRAME_BYTES])
def test_chunks_of_any_size_are_framed_alike(chunk_bytes: int) -> None:
    pcm = frames("...vvvvvvv.v" + "." * pause_frames(TURN_PAUSE) + "vvvvvv")

    framed = feed(SpeechDetector(), pcm)
    chunked = feed(SpeechDetector(), pcm, chunk_bytes=chunk_bytes)

    assert chunked == framed


def test_a_trailing_partial_frame_waits_for_the_rest() -> None:
    detector = SpeechDetector()

    assert feed(detector, VOICE[: FRAME_BYTES // 2]) == []
    assert feed(detector, frames("v" * 5)) == []


def test_an_utterance_confirmed_at_the_threshold_is_voiced_until_its_last_voiced_frame() -> None:
    detector = SpeechDetector()

    feed(detector, frames("vvvvvv"))

    assert list(detector.cut()) == [SpeechEnded(at(6))]


# Voice on (ADR 0015): short pauses also end pieces, and pauses that end a question are told.


def voiced_only(events: Iterable[SpeechEvent]) -> list[SpeechEvent]:
    return [e for e in events if not isinstance(e, SpeechPaused | SpeechResumed)]


def without_voice_splits(events: Iterable[SpeechEvent]) -> list[str]:
    return [k for k in kinds(voiced_only(events)) if k not in {"SpeechSplit", "SpeechGap"}]


def test_with_voice_a_short_pause_ends_a_piece_and_a_longer_one_is_told_after_it() -> None:
    question_pause = pause_frames(QUESTION_PAUSE)

    events = feed(SpeechDetector(voice=True), frames("v" * 10 + "." * question_pause + "v" * 10))

    assert kinds(events) == [
        "SpeechStarted",
        "SpeechSplit",
        "SpeechPaused",
        "SpeechGap",
        "SpeechResumed",
    ]
    split, told, gap, resumed = events_of(
        events, SpeechSplit, SpeechPaused, SpeechGap, SpeechResumed
    )
    assert split == SpeechSplit(at(10))
    assert gap == SpeechGap(question_pause * FRAME)  # all of it, not just the piece pause
    assert told == SpeechPaused(at(10))
    assert resumed == SpeechResumed(at(10 + question_pause))


def events_of(events: list[SpeechEvent], *types: type) -> list[SpeechEvent]:
    return [next(e for e in events if isinstance(e, kind)) for kind in types]


def test_with_voice_a_pause_shorter_than_a_question_pause_is_not_told() -> None:
    gap = pause_frames(VOICE_PIECE_PAUSE)

    events = feed(SpeechDetector(voice=True), frames("v" * 10 + "." * gap + "v" * 10))

    assert kinds(events) == ["SpeechStarted", "SpeechSplit", "SpeechGap", "SpeechResumed"]


def test_with_voice_speech_after_a_told_pause_is_told_whatever_cut_the_piece() -> None:
    [(eight, breath), _] = PIECE_PAUSES
    long, pause = eight // FRAME, pause_frames(QUESTION_PAUSE)
    assert breath < VOICE_PIECE_PAUSE  # so the breath cuts the piece, not the voice pause

    events = feed(SpeechDetector(voice=True), frames("v" * long + "." * pause + "v" * 5))

    assert SpeechPaused(at(long)) in events
    assert SpeechResumed(at(long + pause)) in events


def test_with_voice_the_end_of_an_utterance_is_told_as_a_pause_once() -> None:
    detector = SpeechDetector(voice=True)

    events = feed(detector, frames("v" * 10 + "." * pause_frames(TURN_PAUSE)))

    assert kinds(events) == ["SpeechStarted", "SpeechSplit", "SpeechPaused", "SpeechEnded"]


def test_with_voice_a_gap_in_delivery_ends_the_utterance_then_tells_the_pause() -> None:
    detector = SpeechDetector(voice=True)

    feed(detector, frames("v" * 10))
    events = feed(detector, frames("v"), start_frame=10 + pause_frames(TURN_PAUSE) + 5)

    assert kinds(events) == ["SpeechEnded", "SpeechPaused"]
    assert events[-1] == SpeechPaused(at(10))


def test_with_voice_no_audio_arriving_ends_the_piece_and_tells_the_pause_now() -> None:
    detector = SpeechDetector(voice=True)
    feed(detector, frames("v" * 10))

    events = [e for e in detector.pause() if not isinstance(e, SpeechVoiced)]

    assert events == [SpeechSplit(at(10)), SpeechPaused(at(10))]
    assert list(detector.pause()) == []
    assert detector.speaking


def test_without_voice_pausing_does_nothing() -> None:
    detector = SpeechDetector()
    feed(detector, frames("v" * 10))

    assert list(detector.pause()) == []


@pytest.mark.parametrize(
    "pattern",
    [
        "v" * 10 + "." * 20 + "v" * 10 + "." * 70,
        "v" * 40 + "." * 10 + "v" * 5 + "." * 30 + "v" * 20 + "." * 70,
        ("v" * 30 + "." * 18) * 12 + "." * 70,
        "v" * 900 + "." * 30 + "v" * 10 + "." * 70,
    ],
)
def test_utterance_boundaries_and_audio_are_the_same_with_voice_on(pattern: str) -> None:
    pcm = frames(pattern)

    without = feed(SpeechDetector(), pcm)
    with_voice = feed(SpeechDetector(voice=True), pcm)

    assert without_voice_splits(with_voice) == without_voice_splits(without)
    assert [e for e in with_voice if isinstance(e, SpeechStarted | SpeechEnded)] == [
        e for e in without if isinstance(e, SpeechStarted | SpeechEnded)
    ]
    assert [e for e in with_voice if isinstance(e, SpeechAudio)] == [
        e for e in without if isinstance(e, SpeechAudio)
    ]


# Runs of voice, told as they pass the duck, pause and backchannel marks (ticket 35).

DUCK, PAUSE, BACKCHANNEL = DetectionTiming().voiced_marks


def runs(events: Iterable[SpeechEvent]) -> list[SpeechVoiced]:
    return [e for e in events if isinstance(e, SpeechVoiced)]


def test_a_run_of_voice_is_told_as_it_passes_each_mark() -> None:
    events = feed(SpeechDetector(voice=True), frames("v" * 30))

    assert runs(events) == [
        SpeechVoiced(at(0), pause_frames(DUCK) * FRAME),
        SpeechVoiced(at(0), pause_frames(PAUSE) * FRAME),
        SpeechVoiced(at(0), pause_frames(BACKCHANNEL) * FRAME),
    ]


def test_the_duck_mark_is_told_long_before_speech_is_confirmed() -> None:
    events = feed(SpeechDetector(voice=True), frames("v" * pause_frames(DUCK)))

    assert kinds(events) == []
    assert runs(events) == [SpeechVoiced(at(0), pause_frames(DUCK) * FRAME)]


def test_a_short_run_that_passed_a_mark_is_told_over_when_it_breaks() -> None:
    voiced = pause_frames(DUCK) + 1

    events = feed(SpeechDetector(voice=True), frames("v" * voiced + "..."))

    assert runs(events) == [
        SpeechVoiced(at(0), pause_frames(DUCK) * FRAME),
        SpeechVoiced(at(0), voiced * FRAME, over=True),
    ]


def test_a_gap_of_two_frames_keeps_the_run_going() -> None:
    events = feed(SpeechDetector(voice=True), frames("vvv..vvv..vvv"))

    assert [e.since for e in runs(events)] == [at(0), at(0)]
    assert not any(e.over for e in runs(events))


def test_a_run_too_short_for_the_first_mark_is_never_told() -> None:
    assert runs(feed(SpeechDetector(voice=True), frames("v..." * 5))) == []


def test_runs_are_told_only_with_voice_on() -> None:
    assert runs(feed(SpeechDetector(), frames("v" * 30 + "...."))) == []


def test_no_audio_arriving_ends_the_run() -> None:
    detector = SpeechDetector(voice=True)
    feed(detector, frames("v" * pause_frames(PAUSE)))

    assert runs(detector.pause()) == [SpeechVoiced(at(0), pause_frames(PAUSE) * FRAME, over=True)]


def test_a_told_run_too_short_to_be_speech_still_waits_for_quiet() -> None:
    detector = SpeechDetector(voice=True)
    feed(detector, frames("v" * pause_frames(DUCK)))

    assert detector.waits_for_quiet and not detector.speaking
    assert [run.over for run in runs(detector.pause())] == [True]
    assert not detector.waits_for_quiet


def test_inconsistent_timing_is_refused() -> None:
    with pytest.raises(ValueError, match="sentence pause"):
        DetectionTiming(sentence_pause=TURN_PAUSE)
    with pytest.raises(ValueError, match="question pause"):
        DetectionTiming(question_pause=TURN_PAUSE)


def test_a_gap_in_delivery_leaves_nothing_from_before_it_in_the_next_utterance() -> None:
    detector = SpeechDetector()
    assert feed(detector, frames("v" * 5)) == []

    later = 10_000
    assert kinds(feed(detector, frames("v"), start_frame=later)) == []
    [started, *_] = feed(detector, frames("v" * 8), start_frame=later + 1)

    assert isinstance(started, SpeechStarted)
    assert started.at == at(later)


def test_a_run_of_voice_does_not_outlast_a_gap_in_delivery() -> None:
    detector = SpeechDetector(voice=True)
    feed(detector, frames("v"))

    events = feed(detector, frames("v"), start_frame=10_000)

    assert [e for e in events if isinstance(e, SpeechVoiced)] == []


def test_packets_timed_unevenly_keep_the_first_word() -> None:
    detector = SpeechDetector()
    feed(detector, frames("v" * 5))

    uneven = 5 + 4  # 120 ms late: jitter, not a mute.
    [started, *_] = feed(detector, frames("v"), start_frame=uneven)

    assert isinstance(started, SpeechStarted)
    assert started.at == at(0)
