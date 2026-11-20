from cocall.meetings.disclosure import MEET_CHAT_LIMIT, disclosure_notice


def test_the_notice_names_the_owner() -> None:
    assert disclosure_notice("Asha Rao") == "CoCall is transcribing this meeting for Asha Rao."


def test_a_very_long_owner_name_is_shortened_to_fit_meet_chat() -> None:
    notice = disclosure_notice("A" * 2000)

    assert len(notice) <= MEET_CHAT_LIMIT == 500
    assert notice.startswith("CoCall is transcribing this meeting for AAAA")
    assert notice.endswith("….")


def test_surrounding_whitespace_in_the_name_is_dropped() -> None:
    assert disclosure_notice("  Ravi \n") == "CoCall is transcribing this meeting for Ravi."
