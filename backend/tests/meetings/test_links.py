"""Links to one call read as the same call however they were copied, and links to no call are
refused."""

import pytest

from app.meetings import NotACallLinkError, Platform, UnsupportedMeetingUrlError
from app.meetings.links import read_link

THREAD = "19%3ameeting_MjA5%40thread.v2"


@pytest.mark.parametrize(
    "links",
    [
        [
            "https://meet.google.com/abc-defg-hij",
            "https://meet.google.com/abc-defg-hij?authuser=1",
            "https://meet.google.com/ABC-DEFG-HIJ/#x",
            "https://meet.google.com/abcdefghij",
        ],
        [
            "https://zoom.us/j/81234567890",
            "https://acme.zoom.us/j/81234567890?pwd=secret#success",
            "https://us02web.zoom.us/s/81234567890",
            "https://app.zoom.us/wc/join/81234567890",
            "https://app.zoom.us/wc/81234567890/start",
        ],
        [
            f"https://teams.microsoft.com/l/meetup-join/{THREAD}/0?context=%7b%22Tid%22%7d",
            "https://teams.microsoft.com/l/meetup-join/19:meeting_MjA5@thread.v2/0",
            "https://teams.microsoft.com/dl/launcher/launcher.html?url=%2F_%23%2Fl%2Fmeetup-join"
            "%2F19%3Ameeting_MjA5%40thread.v2%2F0%3Fcontext%3Dx&type=meetup-join",
            "https://teams.microsoft.com/_#/l/meetup-join/19:meeting_MjA5@thread.v2/0?x=1",
        ],
        [
            "https://teams.live.com/meet/9312345678901?p=abc",
            "https://teams.live.com/meet/9312345678901",
        ],
    ],
    ids=["meet", "zoom", "teams", "teams-live"],
)
def test_every_way_of_writing_one_calls_link_is_the_same_call(links: list[str]) -> None:
    assert len({read_link(link).call_key for link in links}) == 1


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("https://meet.google.com/abc-defg-hij", "https://meet.google.com/abc-defg-hik"),
        ("https://zoom.us/j/1", "https://zoom.us/j/12"),
        ("https://acme.zoom.us/my/asha", "https://other.zoom.us/my/asha"),
        # One channel, two meetings.
        (
            "https://teams.microsoft.com/l/meetup-join/19%3aabc%40thread.tacv2/1700000000001",
            "https://teams.microsoft.com/l/meetup-join/19%3aabc%40thread.tacv2/1700000000002",
        ),
    ],
)
def test_different_calls_stay_apart(one: str, other: str) -> None:
    assert read_link(one).call_key != read_link(other).call_key


@pytest.mark.parametrize(
    ("link", "platform"),
    [
        ("https://meet.google.com", Platform.GOOGLE_MEET),
        ("https://meet.google.com/new", Platform.GOOGLE_MEET),
        ("https://meet.google.com/landing", Platform.GOOGLE_MEET),
        ("https://zoom.us/pricing", Platform.ZOOM),
        ("https://zoom.us/j/", Platform.ZOOM),
        ("https://teams.microsoft.com/v2/", Platform.TEAMS),
        ("https://teams.microsoft.com/l/meetup-join/19%3a%00/0", Platform.TEAMS),
    ],
)
def test_a_page_that_is_no_call_is_refused_by_platform(link: str, platform: Platform) -> None:
    with pytest.raises(NotACallLinkError) as refused:
        read_link(link)
    assert refused.value.platform is platform


def test_another_site_is_not_a_meeting_link() -> None:
    with pytest.raises(UnsupportedMeetingUrlError) as refused:
        read_link("https://example.com/j/1")
    assert not isinstance(refused.value, NotACallLinkError)
