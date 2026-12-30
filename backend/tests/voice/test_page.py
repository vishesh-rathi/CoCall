"""The Output Media page's link to the backend: one live socket per meeting, PCM out with its
segment number, control messages out, the page's reports in."""

import contextlib
import json
import struct
from uuid import uuid4

import anyio
import pytest

from app.core.lifetimes import MeetingLifetimes
from app.transcript.model import MeetingId
from app.voice.page import Control, PageReport, VoicePages, VoiceState, tone_pcm


class FakeSocket:
    """A page's socket: what it was sent, and reports queued for the backend to receive."""

    def __init__(self) -> None:
        self.texts: list[dict[str, object]] = []
        self.frames: list[bytes] = []
        self.closed_with: int | None = None
        self._send, self._receive = anyio.create_memory_object_stream[str](10)

    async def send_text(self, data: str) -> None:
        if self.closed_with is not None:
            raise RuntimeError("closed")
        self.texts.append(json.loads(data))

    async def send_bytes(self, data: bytes) -> None:
        if self.closed_with is not None:
            raise RuntimeError("closed")
        self.frames.append(data)

    async def receive_text(self) -> str:
        try:
            return await self._receive.receive()
        except anyio.EndOfStream:
            raise Disconnected from None

    async def close(self, code: int = 1000) -> None:
        self.closed_with = code
        self._send.close()

    async def report(self, message: str) -> None:
        await self._send.send(message)

    def hang_up(self) -> None:
        self._send.close()


class Disconnected(Exception):
    pass


def a_meeting() -> MeetingId:
    return uuid4()


async def serving(pages: VoicePages, meeting: MeetingId, socket: FakeSocket) -> None:
    with contextlib.suppress(Disconnected):
        await pages.serve(meeting, socket)


async def test_a_connected_page_is_told_the_state_and_gets_pcm_tagged_with_its_segment() -> None:
    pages = VoicePages(lifetimes=MeetingLifetimes())
    meeting, socket = a_meeting(), FakeSocket()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(serving, pages, meeting, socket)
        await anyio.wait_all_tasks_blocked()

        assert await pages.play(meeting, 7, b"\x01\x00\x02\x00")

        socket.hang_up()

    assert socket.texts[0] == {"type": "state", "state": "idle"}
    assert socket.frames == [struct.pack(">I", 7) + b"\x01\x00\x02\x00"]


async def test_controls_and_state_changes_reach_the_page() -> None:
    pages = VoicePages(lifetimes=MeetingLifetimes())
    meeting, socket = a_meeting(), FakeSocket()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(serving, pages, meeting, socket)
        await anyio.wait_all_tasks_blocked()

        assert await pages.control(meeting, Control.STOP)
        await pages.set_state(meeting, VoiceState.SPEAKING)

        socket.hang_up()

    assert socket.texts[1:] == [{"type": "stop"}, {"type": "state", "state": "speaking"}]


async def test_a_page_connecting_later_is_told_the_current_state() -> None:
    pages = VoicePages(lifetimes=MeetingLifetimes())
    meeting, socket = a_meeting(), FakeSocket()
    await pages.set_state(meeting, VoiceState.LISTENING)
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(serving, pages, meeting, socket)
        await anyio.wait_all_tasks_blocked()
        socket.hang_up()

    assert socket.texts == [{"type": "state", "state": "listening"}]


async def test_nothing_is_played_to_a_meeting_whose_page_is_not_connected() -> None:
    pages = VoicePages(lifetimes=MeetingLifetimes())

    assert not await pages.play(a_meeting(), 1, b"\x00\x00")
    assert not await pages.control(a_meeting(), Control.STOP)


async def test_a_newer_page_connection_takes_over_and_the_older_is_closed() -> None:
    pages = VoicePages(lifetimes=MeetingLifetimes())
    meeting, older, newer = a_meeting(), FakeSocket(), FakeSocket()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(serving, pages, meeting, older)
        await anyio.wait_all_tasks_blocked()
        tasks.start_soon(serving, pages, meeting, newer)
        await anyio.wait_all_tasks_blocked()

        await pages.play(meeting, 1, b"\x00\x00")

        newer.hang_up()

    assert older.closed_with == 4001
    assert older.frames == []
    assert len(newer.frames) == 1


async def test_the_pages_reports_are_passed_on_and_malformed_ones_skipped() -> None:
    heard: list[tuple[MeetingId, PageReport]] = []

    async def on_report(meeting_id: MeetingId, report: PageReport) -> None:
        heard.append((meeting_id, report))

    pages = VoicePages(on_report=on_report, lifetimes=MeetingLifetimes())
    meeting, socket = a_meeting(), FakeSocket()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(serving, pages, meeting, socket)
        await socket.report('{"type": "ready"}')
        await socket.report('{"type": "playing", "segment": 3}')
        await socket.report("not json")
        await socket.report('{"type": "stopped", "segment": 3, "samples": 4800}')
        await socket.report('{"type": "stopped", "segment": -1, "samples": 1}')
        await socket.report('{"type": "ready", "padding": "' + "x" * 1_000_000 + '"}')
        await anyio.wait_all_tasks_blocked()
        socket.hang_up()

    assert heard == [
        (meeting, PageReport("ready")),
        (meeting, PageReport("playing", segment=3)),
        (meeting, PageReport("stopped", segment=3, samples=4800)),
    ]


async def test_a_page_that_went_away_mid_send_is_forgotten() -> None:
    pages = VoicePages(lifetimes=MeetingLifetimes())
    meeting, socket = a_meeting(), FakeSocket()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(serving, pages, meeting, socket)
        await anyio.wait_all_tasks_blocked()
        socket.closed_with = 1006

        assert not await pages.play(meeting, 1, b"\x00\x00")
        assert not await pages.control(meeting, Control.STOP)

        socket.hang_up()


@pytest.mark.parametrize("seconds", [0.5, 2.0])
def test_the_tone_is_16_khz_mono_pcm_of_the_asked_length(seconds: float) -> None:
    pcm = tone_pcm(seconds)

    assert len(pcm) == int(16_000 * seconds) * 2
    assert max(abs(s) for (s,) in struct.iter_unpack("<h", pcm)) > 1_000


async def test_superseded_page_cannot_report_playback_during_handoff() -> None:
    heard: list[PageReport] = []

    async def report(meeting_id: MeetingId, value: PageReport) -> None:
        heard.append(value)

    class LatePage(FakeSocket):
        async def close(self, code: int = 1000) -> None:
            await self.report('{"type":"stopped","segment":1,"samples":50}')
            await super().close(code)

    pages = VoicePages(lifetimes=MeetingLifetimes(), on_report=report)
    meeting, older, newer = a_meeting(), LatePage(), FakeSocket()
    async with anyio.create_task_group() as group:
        group.start_soon(serving, pages, meeting, older)
        await anyio.wait_all_tasks_blocked()
        group.start_soon(serving, pages, meeting, newer)
        await anyio.wait_all_tasks_blocked()
        newer.hang_up()
    assert heard == []
