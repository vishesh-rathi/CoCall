"""What the page was sent of one answer, and what it reports hearing of it."""

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.speech.model import BYTES_PER_SAMPLE, SAMPLE_RATE_HZ, loop_seconds
from app.transcript.model import MeetingId
from app.voice.page import PageReport, VoicePages

log = logging.getLogger(__name__)

_HEARD_GRACE_S = 2.0
"""Beyond the audio still to play, how long to wait for the page to say it was heard."""
_STOP_REPORT_S = 1.0
"""After a stop, how long to wait for the page to say how far it got."""


class Hold(Protocol):
    """Whoever may pause the page for a while (`GivingWay`)."""

    @property
    def held(self) -> bool: ...

    @property
    def resumes(self) -> int: ...


@dataclass(slots=True)
class Segment:
    number: int
    text: str
    """Empty for a phrase, which never reaches the Transcript."""
    sent: int = 0
    """Samples sent to the page."""
    sent_all: bool = False
    heard: int = 0
    """Samples the page reports played."""
    started_at: datetime | None = None

    @property
    def heard_all(self) -> bool:
        return self.heard >= self.sent


class Playback:
    def __init__(self, pages: VoicePages, meeting_id: MeetingId) -> None:
        self._pages = pages
        self._meeting_id = meeting_id
        self._segments: dict[int, Segment] = {}
        self._changed = asyncio.Event()
        self._stop_reported = False
        self.first_heard_at: float | None = None
        """On the loop's clock."""
        self.last_heard_at: datetime | None = None
        self.silenced_at: float | None = None
        """When the page last said it had gone quiet (paused or stopped), on the loop's clock."""

    def add(self, segment: Segment) -> None:
        """Count `segment` as part of the answer, before any of it is sent."""
        self._segments[segment.number] = segment

    async def send(self, segment: Segment, pcm: bytes) -> bool:
        """False if the meeting's page is gone."""
        if not await self._pages.play(self._meeting_id, segment.number, pcm):
            log.warning("The voice page of meeting %s is gone mid-answer", self._meeting_id)
            return False
        segment.sent += len(pcm) // BYTES_PER_SAMPLE
        return True

    def report(self, report: PageReport, now: datetime) -> None:
        if report.kind in ("paused", "stopped"):
            self.silenced_at = loop_seconds()
            self._stop_reported = self._stop_reported or report.kind == "stopped"
            self._changed.set()
        segment = self._segments.get(report.segment) if report.segment is not None else None
        if segment is None:
            return
        if report.kind == "playing" and segment.started_at is None:
            segment.started_at = now
            if self.first_heard_at is None:
                self.first_heard_at = loop_seconds()
        if report.kind in ("drained", "paused", "stopped") and report.samples is not None:
            segment.heard = max(segment.heard, report.samples)
            self.last_heard_at = now
        self._changed.set()

    @property
    def any_sent(self) -> bool:
        return any(s.sent for s in self._segments.values())

    @property
    def sentences_heard_whole(self) -> int:
        return sum(s.sent_all and s.heard_all for s in self._segments.values() if s.text)

    @property
    def started_at(self) -> datetime | None:
        return min((s.started_at for s in self._segments.values() if s.started_at), default=None)

    def heard_text(self) -> str:
        """The answer's text as far as it was heard, the last segment heard trimmed to the
        word."""
        said: list[str] = []
        for segment in self._segments.values():
            if not segment.text or segment.sent == 0:
                continue
            if not segment.sent_all:
                break  # No total duration to estimate words from a truncated synthesis.
            if segment.heard_all:
                said.append(segment.text)
                continue
            if segment.heard > 0:
                words = segment.text.split()
                kept = round(len(words) * segment.heard / segment.sent)
                if kept:
                    said.append(" ".join(words[:kept]))
            break
        return " ".join(said)

    async def wait_until_heard(self, hold: Hold) -> None:
        """Until the page has played all it was sent, or stops saying how far it got. While
        `hold` has it paused it waits on; a stop ends this from outside."""
        while not all(s.heard_all for s in self._segments.values()):
            # Whole segments, whatever was heard of them: a resumed page starts one again.
            unheard = sum(s.sent for s in self._segments.values() if not s.heard_all)
            resumes = hold.resumes
            self._changed.clear()
            try:
                await asyncio.wait_for(
                    self._changed.wait(), unheard / SAMPLE_RATE_HZ + _HEARD_GRACE_S
                )
            except TimeoutError:
                if hold.held or hold.resumes != resumes:
                    continue
                log.warning("The voice page of meeting %s stopped reporting", self._meeting_id)
                return

    async def wait_for_stop_report(self) -> None:
        deadline = loop_seconds() + _STOP_REPORT_S
        while not self._stop_reported:
            self._changed.clear()
            left = deadline - loop_seconds()
            if left <= 0:
                log.warning("The voice page of meeting %s didn't report its stop", self._meeting_id)
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), left)
