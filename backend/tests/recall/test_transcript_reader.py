from datetime import UTC, datetime
from uuid import uuid4

import pytest

from cocall.recall import RecallPayloadError, RecallTranscriptReader
from cocall.transcript.model import Participant, Utterance
from tests.recall.packets import audio_packet, speech_on_packet, transcript_packet

MEETING_ID = uuid4()


def test_transcript_becomes_utterance_timed_from_the_recording_start() -> None:
    reader = RecallTranscriptReader(MEETING_ID)
    reader.read(speech_on_packet(absolute="2026-11-20T10:00:10Z", relative=10.0))

    utterance = reader.read(
        transcript_packet(
            words=[("Namaste", 10.5, 11.0), ("everyone", 11.0, 11.75)],
            participant_id=100,
            name="Asha",
            language_code="hi",
        )
    )

    assert utterance == Utterance(
        meeting_id=MEETING_ID,
        participant=Participant(key="100", name="Asha"),
        started_at=datetime(2026, 11, 20, 10, 0, 10, 500_000, tzinfo=UTC),
        ended_at=datetime(2026, 11, 20, 10, 0, 11, 750_000, tzinfo=UTC),
        text="Namaste everyone",
        language="hi",
    )


def test_before_any_participant_event_recording_start_is_estimated_from_arrival() -> None:
    arrived_at = datetime(2026, 11, 20, 10, 0, 20, tzinfo=UTC)
    reader = RecallTranscriptReader(MEETING_ID, clock=lambda: arrived_at)

    utterance = reader.read(transcript_packet(words=[("Hello", 18.0, 18.5), ("all", 18.5, 19.0)]))

    assert utterance is not None
    assert utterance.started_at == datetime(2026, 11, 20, 10, 0, 19, tzinfo=UTC)
    assert utterance.ended_at == datetime(2026, 11, 20, 10, 0, 20, tzinfo=UTC)


def test_estimated_recording_start_is_kept_so_utterances_stay_in_spoken_order() -> None:
    arrivals = iter(
        [
            datetime(2026, 11, 20, 10, 0, 20, tzinfo=UTC),
            datetime(2026, 11, 20, 10, 0, 30, tzinfo=UTC),
        ]
    )
    reader = RecallTranscriptReader(MEETING_ID, clock=lambda: next(arrivals))
    reader.read(transcript_packet(words=[("Hello", 18.0, 19.0)]))

    later = reader.read(transcript_packet(words=[("Again", 20.0, 21.0)]))

    assert later is not None
    assert later.started_at == datetime(2026, 11, 20, 10, 0, 21, tzinfo=UTC)


def anchored_reader() -> RecallTranscriptReader:
    reader = RecallTranscriptReader(MEETING_ID)
    reader.read(speech_on_packet(absolute="2026-11-20T10:00:00Z", relative=0.0))
    return reader


def test_word_without_end_time_ends_where_it_starts() -> None:
    utterance = anchored_reader().read(
        transcript_packet(words=[("Haan", 4.0, 4.5), ("ji", 5.0, None)])
    )

    assert utterance is not None
    assert utterance.ended_at == datetime(2026, 11, 20, 10, 0, 5, tzinfo=UTC)


def test_transcript_without_words_is_no_utterance() -> None:
    assert anchored_reader().read(transcript_packet(words=[])) is None


def test_unnamed_participant_gets_the_same_placeholder_as_audio() -> None:
    utterance = anchored_reader().read(
        transcript_packet(words=[("Hi", 1.0, 1.5)], participant_id=7, name=None)
    )

    assert utterance is not None
    assert utterance.participant == Participant(key="7", name="Participant 7")


@pytest.mark.parametrize(
    "message",
    [audio_packet(), '{"event": "transcript.data", "data": {}}', "not json"],
)
def test_unrecognised_messages_are_rejected(message: str) -> None:
    with pytest.raises(RecallPayloadError):
        anchored_reader().read(message)


def test_participant_event_replaces_an_estimated_recording_start() -> None:
    reader = RecallTranscriptReader(
        MEETING_ID, clock=lambda: datetime(2026, 11, 20, 10, 0, 20, tzinfo=UTC)
    )
    reader.read(transcript_packet(words=[("Hello", 18.0, 19.0)]))
    reader.read(speech_on_packet(absolute="2026-11-20T10:00:30Z", relative=30.0))

    later = reader.read(transcript_packet(words=[("Again", 31.0, 32.0)]))

    assert later is not None
    assert later.started_at == datetime(2026, 11, 20, 10, 0, 31, tzinfo=UTC)
