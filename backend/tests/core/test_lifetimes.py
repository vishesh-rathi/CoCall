"""A meeting's life in this process: what services keep for it goes when it is over, every
wind-down hears of it once, and its mutes last until then."""

from collections import Counter
from uuid import UUID, uuid4

from app.core.lifetimes import MeetingLifetimes, Mute

MEETING = uuid4()
OTHER = uuid4()


async def test_what_a_service_keeps_for_a_meeting_goes_when_that_meeting_is_over() -> None:
    lifetimes = MeetingLifetimes()
    floors = lifetimes.keep(dict[UUID, str]())
    flags = lifetimes.keep(dict[UUID, Counter[str]]())
    floors[MEETING] = floors[OTHER] = "Asha speaking"
    flags[MEETING] = Counter(ben=2)

    await lifetimes.over(MEETING)

    assert floors == {OTHER: "Asha speaking"}
    assert flags == {}


async def test_every_wind_down_hears_once_even_when_another_fails() -> None:
    lifetimes = MeetingLifetimes()
    heard: list[UUID] = []

    async def broken(_meeting_id: UUID) -> None:
        raise RuntimeError("voice cleanup failed")

    async def wind_down(meeting_id: UUID) -> None:
        heard.append(meeting_id)

    lifetimes.when_over(broken)
    lifetimes.when_over(wind_down)

    await lifetimes.over(MEETING)

    assert heard == [MEETING]


async def test_a_wind_down_still_reads_the_meeting_as_over() -> None:
    lifetimes = MeetingLifetimes()
    seen: list[bool] = []

    async def wind_down(meeting_id: UUID) -> None:
        seen.append(lifetimes.is_over(meeting_id))

    lifetimes.when_over(wind_down)
    await lifetimes.over(MEETING)

    assert seen == [True]
    assert not lifetimes.is_over(OTHER)


async def test_voice_and_chat_mute_apart_and_both_go_when_the_meeting_is_over() -> None:
    lifetimes = MeetingLifetimes()

    lifetimes.mute(MEETING, Mute.VOICE, True)
    assert lifetimes.is_muted(MEETING, Mute.VOICE)
    assert not lifetimes.is_muted(MEETING, Mute.CHAT)
    assert not lifetimes.is_muted(OTHER, Mute.VOICE)

    lifetimes.mute(MEETING, Mute.CHAT, True)
    lifetimes.mute(MEETING, Mute.VOICE, False)
    assert not lifetimes.is_muted(MEETING, Mute.VOICE)
    assert lifetimes.is_muted(MEETING, Mute.CHAT)

    await lifetimes.over(MEETING)
    assert not lifetimes.is_muted(MEETING, Mute.CHAT)


async def test_only_the_latest_meetings_over_are_remembered() -> None:
    lifetimes = MeetingLifetimes(remembered_over=2)
    first, second, third = uuid4(), uuid4(), uuid4()

    for meeting_id in (first, second, third):
        await lifetimes.over(meeting_id)

    assert not lifetimes.is_over(first)
    assert lifetimes.is_over(second)
    assert lifetimes.is_over(third)


async def test_nothing_is_kept_again_for_a_meeting_already_over() -> None:
    """An answer still winding down writes its last state after the meeting ended; kept, it
    would stay for the life of the process, as nothing would clear it again."""
    lifetimes = MeetingLifetimes()
    states = lifetimes.keep(dict[UUID, str]())
    states[MEETING] = "speaking"
    await lifetimes.over(MEETING)

    states[MEETING] = "idle"
    states.setdefault(MEETING, "idle")
    states.update({MEETING: "idle"})
    states[OTHER] = "listening"

    assert states == {OTHER: "listening"}


async def test_delete_and_status_poll_wind_down_only_once() -> None:
    lifetimes = MeetingLifetimes()
    heard: list[UUID] = []

    async def finished(meeting_id: UUID) -> None:
        heard.append(meeting_id)

    lifetimes.when_over(finished)
    await lifetimes.over(MEETING)
    await lifetimes.over(MEETING)
    assert heard == [MEETING]
