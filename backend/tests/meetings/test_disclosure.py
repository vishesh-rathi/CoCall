from app.bridge import CHAT_LIMIT
from app.meetings.disclosure import AI_DISCLAIMER, PROCESSING, disclosure_notice

ASK_ALOUD = ' Say "Hey CoCall" to ask me something.'


def test_the_notice_names_the_owner_the_processing_and_that_the_agent_is_an_ai() -> None:
    assert disclosure_notice("Asha Rao") == (
        "CoCall is transcribing this meeting for Asha Rao. Its audio and text are processed by "
        "third-party AI services to transcribe and answer. I'm an AI: my answers can be wrong, "
        "so please check anything important against the source material rather than relying "
        "on me alone."
    )


def test_a_very_long_owner_name_is_shortened_to_fit_meet_chat() -> None:
    notice = disclosure_notice("A" * 2000)

    assert len(notice) <= CHAT_LIMIT
    assert notice.startswith("CoCall is transcribing this meeting for AAAA")
    assert notice.endswith("…." + PROCESSING + AI_DISCLAIMER)


def test_surrounding_whitespace_in_the_name_is_dropped() -> None:
    assert disclosure_notice("  Ravi \n") == (
        "CoCall is transcribing this meeting for Ravi." + PROCESSING + AI_DISCLAIMER
    )


def test_a_name_that_exactly_fits_is_kept_whole() -> None:
    room = CHAT_LIMIT - len(
        "CoCall is transcribing this meeting for ." + PROCESSING + AI_DISCLAIMER
    )

    notice = disclosure_notice("B" * room)

    assert len(notice) == CHAT_LIMIT
    assert "…" not in notice
    assert len(disclosure_notice("B" * (room + 1))) == CHAT_LIMIT


def test_with_voice_on_the_notice_says_how_to_ask_aloud() -> None:
    assert disclosure_notice("Asha Rao", voice=True) == (
        "CoCall is transcribing this meeting for Asha Rao." + PROCESSING + ASK_ALOUD + AI_DISCLAIMER
    )


def test_with_voice_on_a_long_name_is_shortened_and_the_how_to_ask_is_kept() -> None:
    notice = disclosure_notice("A" * 2000, voice=True)

    assert len(notice) == CHAT_LIMIT
    assert notice.endswith("…." + PROCESSING + ASK_ALOUD + AI_DISCLAIMER)


def test_without_a_name_the_notice_names_nobody() -> None:
    assert (
        disclosure_notice(None)
        == disclosure_notice("  ")
        == ("CoCall is transcribing this meeting." + PROCESSING + AI_DISCLAIMER)
    )
