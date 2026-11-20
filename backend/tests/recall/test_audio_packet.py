import json
from datetime import UTC, datetime

import pytest

from cocall.recall import RecallPayloadError, parse_audio_packet
from cocall.speech.model import AudioChunk
from cocall.transcript.model import Participant
from tests.recall.packets import audio_packet


def test_packet_becomes_audio_chunk_tagged_with_participant() -> None:
    chunk = parse_audio_packet(audio_packet(participant_id=100, name="Asha", pcm=b"\x01\x02"))

    assert chunk == AudioChunk(
        participant=Participant(key="100", name="Asha"),
        captured_at=datetime(2026, 11, 20, 10, 15, 30, 250_000, tzinfo=UTC),
        pcm=b"\x01\x02",
    )


def test_unnamed_participant_gets_a_stable_placeholder_name() -> None:
    chunk = parse_audio_packet(audio_packet(participant_id=7, name=None))

    assert chunk.participant == Participant(key="7", name="Participant 7")


def test_silent_participant_packet_has_empty_pcm() -> None:
    chunk = parse_audio_packet(audio_packet(pcm=b""))

    assert chunk.pcm == b""


def test_other_events_are_rejected() -> None:
    message = json.loads(audio_packet())
    message["event"] = "transcript.data"

    with pytest.raises(RecallPayloadError):
        parse_audio_packet(json.dumps(message))


def test_malformed_packet_is_rejected() -> None:
    with pytest.raises(RecallPayloadError):
        parse_audio_packet('{"event": "audio_separate_raw.data", "data": {}}')


def test_non_json_packet_is_rejected() -> None:
    with pytest.raises(RecallPayloadError):
        parse_audio_packet("not json")
