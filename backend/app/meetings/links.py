"""Meeting links: which platform one is for, whether it leads to a call at all, and which call,
so two links to the same call are known for the same."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import SplitResult, unquote, urlsplit

from app.meetings.model import Platform


class UnsupportedMeetingUrlError(ValueError):
    def __init__(self, url: str) -> None:
        super().__init__(f"Not a Google Meet, Zoom or Teams link: {url!r}")


class NotACallLinkError(UnsupportedMeetingUrlError):
    """The right website, but not the address of a call: its home or pricing page, say."""

    def __init__(self, platform: Platform) -> None:
        ValueError.__init__(self, f"A {platform.label} link that leads to no call")
        self.platform = platform


@dataclass(frozen=True, slots=True)
class CallLink:
    platform: Platform
    call_key: str
    """The same for every link to one call, whatever its passcode, account or tracking parts."""


def read_link(url: str) -> CallLink:
    """Raises UnsupportedMeetingUrlError, or its NotACallLinkError."""
    parts, platform = _parsed(url.strip())
    key = _KEYS[platform](parts)
    if key is None or not key.isprintable():
        raise NotACallLinkError(platform)
    return CallLink(platform, f"{platform.value}:{key}")


def _parsed(url: str) -> tuple[SplitResult, Platform]:
    # Python's and browsers' URL parsers disagree on backslashes and user info, so a link either
    # could read as another host is refused rather than parsed.
    if any(c == "\\" or c.isspace() or not c.isprintable() for c in url):
        raise UnsupportedMeetingUrlError(url)
    try:
        parts = urlsplit(url)
    except ValueError as error:  # "https://[zoom.us/j/1"
        raise UnsupportedMeetingUrlError(url) from error
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or "@" in parts.netloc:
        raise UnsupportedMeetingUrlError(url)
    for platform_host, platform in _PLATFORM_HOSTS.items():
        if host == platform_host or host.endswith("." + platform_host):
            return parts, platform
    raise UnsupportedMeetingUrlError(url)


_PLATFORM_HOSTS: dict[str, Platform] = {
    "meet.google.com": Platform.GOOGLE_MEET,
    "zoom.us": Platform.ZOOM,
    "zoom.com": Platform.ZOOM,
    "teams.microsoft.com": Platform.TEAMS,
    "teams.live.com": Platform.TEAMS,
}

_MEET_CODE = re.compile(r"/([a-z]+-[a-z]+-[a-z]+|[a-z]{10})/?", re.IGNORECASE)
_MEET_NICKNAME = re.compile(r"/lookup/([^/]+)/?", re.IGNORECASE)
_ZOOM_NUMBER = re.compile(r"/(?:j|s|w|ej|wc|wc/join)/(\d+)(?:/.*)?", re.IGNORECASE)
_ZOOM_PERSONAL = re.compile(r"/my/([^/]+)/?", re.IGNORECASE)
_TEAMS_THREAD = re.compile(r"/l/meetup-join/([^/?#&]+)(?:/([^/?#&]*))?", re.IGNORECASE)
_TEAMS_NUMBER = re.compile(r"/meet/(\d+)", re.IGNORECASE)


def _meet_key(parts: SplitResult) -> str | None:
    if code := _MEET_CODE.fullmatch(parts.path):
        return code[1].replace("-", "").lower()
    if nickname := _MEET_NICKNAME.fullmatch(parts.path):
        return f"lookup/{unquote(nickname[1]).lower()}"
    return None


def _zoom_key(parts: SplitResult) -> str | None:
    if number := _ZOOM_NUMBER.fullmatch(parts.path):
        return number[1]
    if name := _ZOOM_PERSONAL.fullmatch(parts.path):
        return f"{(parts.hostname or '').lower()}/{unquote(name[1]).lower()}"
    return None


def _teams_key(parts: SplitResult) -> str | None:
    # The address bar wraps the invite's link in a launcher page's query, encoded once more, or
    # puts it after the "#": look for the call anywhere in the link.
    link = unquote(unquote(parts.geturl()))
    if thread := _TEAMS_THREAD.search(link):
        # A channel holds many calls, each named by the message that started it.
        return f"{thread[1]}/{thread[2] or '0'}"
    if number := _TEAMS_NUMBER.search(link):
        return f"{(parts.hostname or '').lower()}/{number[1]}"
    return None


_KEYS: dict[Platform, Callable[[SplitResult], str | None]] = {
    Platform.GOOGLE_MEET: _meet_key,
    Platform.ZOOM: _zoom_key,
    Platform.TEAMS: _teams_key,
}
