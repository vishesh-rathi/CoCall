"""An Utterance's text joined from the pieces Sarvam heard it in, each closed with a full stop."""

from datetime import timedelta

import pytest

from app.speech.pieces import FULL_STOPS, PieceText, joined

SENTENCE_PAUSE = timedelta(seconds=0.7)
BREATH = timedelta(seconds=0.5)
BETWEEN_SENTENCES = timedelta(seconds=1.0)


def text(*pieces: tuple[str, timedelta | None]) -> str:
    return joined([PieceText(t, pause) for t, pause in pieces], SENTENCE_PAUSE)


def test_a_full_stop_where_the_speech_was_cut_mid_sentence_is_dropped() -> None:
    assert (
        text(
            ("आप सभी का स्वागत है आज की इस मीटिंग में।", BETWEEN_SENTENCES),
            ("यह मीटिंग हम।", BREATH),
            ("को कॉल को टेस्ट करने के लिए।", BREATH),
            ("रख रहे हैं।", None),
        )
        == "आप सभी का स्वागत है आज की इस मीटिंग में। यह मीटिंग हम को कॉल को टेस्ट करने के लिए रख रहे हैं।"
    )


@pytest.mark.parametrize("stop", sorted(FULL_STOPS))
def test_every_scripts_full_stop_is_dropped_at_a_cut(stop: str) -> None:
    assert text((f"one{stop}", BREATH), ("two", None)) == "one two"


def test_a_cut_mid_word_is_no_pause() -> None:
    assert text(("Pehle main pric.", timedelta()), ("ing samjhata hoon.", None)) == (
        "Pehle main pric ing samjhata hoon."
    )


def test_question_and_exclamation_marks_are_kept_they_are_heard_in_tone() -> None:
    assert text(("kya bola tha?", BREATH), ("arre!", BREATH), ("theek hai.", None)) == (
        "kya bola tha? arre! theek hai."
    )


def test_an_ellipsis_is_the_speaker_trailing_off_and_stays() -> None:
    assert text(("toh...", BREATH), ("haan.", None)) == "toh... haan."


def test_the_utterances_last_words_keep_their_full_stop_before_an_empty_quiet_tail() -> None:
    assert text(("यह मीटिंग हम।", BREATH), ("रख रहे हैं।", BREATH), ("", None)) == (
        "यह मीटिंग हम रख रहे हैं।"
    )


def test_a_bare_agent_name_on_a_quiet_tail_is_left_out_and_the_end_stays_closed() -> None:
    assert text(("Pricing kya hai?", BREATH), ("Theek hai.", BREATH), ("CoCall.", None)) == (
        "Pricing kya hai? Theek hai."
    )


def test_an_utterance_opening_with_the_agents_name_keeps_it() -> None:
    assert text(("CoCall.", BREATH), ("pricing kya hai?", None)) == "CoCall pricing kya hai?"
