"""Giving way while the Agent speaks (ticket 35): one answer's `Interruption` carried out against
the page and the floor."""

import asyncio

from app.speech.model import VoiceSignal, loop_seconds
from app.transcript.model import MeetingId
from app.voice.floor import Floor
from app.voice.interruptions import Interruption, Phase, StopReason
from app.voice.page import Control, VoicePages

_FLUSH_WITHIN_S = 2.0
"""How long a flush waits for the page to take the controls already on their way."""


class GivingWay:
    """Carries out one answer's `Interruption`: hands it what participants say while the
    Agent's audio is out, sends its controls to the page in order, resumes once the floor is
    free, and stops if nothing is decided in time."""

    def __init__(
        self,
        interruption: Interruption,
        pages: VoicePages,
        meeting_id: MeetingId,
        floor: Floor,
        *,
        floor_gap_s: float,
        floor_wait_s: float,
        decide_within_s: float,
    ) -> None:
        """Resumes once nobody has spoken for `floor_gap_s`, unless someone keeps the floor past
        `floor_wait_s`; stops if nothing is decided within `decide_within_s` of a pause."""
        self.interruption = interruption
        self.stopped = asyncio.Event()
        self.silencing_at: float | None = None
        """When a pause or stop was first sent, on the loop's clock."""
        self.stopped_at: float | None = None
        self._pages = pages
        self._meeting_id = meeting_id
        self._floor = floor
        self._floor_gap_s = floor_gap_s
        self._floor_wait_s = floor_wait_s
        self._decide_within_s = decide_within_s
        self._active = False
        self._controls = asyncio.Queue[Control | None]()
        """Controls to send, in order; None tells the sender to finish."""
        self._sender: asyncio.Task[None] | None = None
        self._resuming: asyncio.Task[None] | None = None
        self._giving_up: asyncio.Task[None] | None = None

    @property
    def held(self) -> bool:
        """Paused, waiting to resume or stop."""
        return self.interruption.phase in (Phase.PAUSED, Phase.RESUMING)

    @property
    def resumes(self) -> int:
        """How often it has gone on after a pause."""
        return self.interruption.resumes

    def start(self) -> None:
        """The Agent's audio is going out: from now on, whoever speaks over it counts."""
        if not self._active:
            self._active = True
            self._sender = asyncio.create_task(self._send_controls())

    def hear(self, signal: VoiceSignal) -> None:
        if self._active:
            self._apply(self.interruption.hear(signal))

    def stop(self, reason: StopReason) -> None:
        self._apply(self.interruption.stop(reason))

    async def flush(self) -> None:
        """Send whatever control is still waiting (a stop) before going on. The sender finishes
        what it is sending rather than being cancelled: a STOP it already took off the queue
        would otherwise be lost, and the Agent would go on talking."""
        if self._sender is not None:
            self._controls.put_nowait(None)
            _, unfinished = await asyncio.wait({self._sender}, timeout=_FLUSH_WITHIN_S)
            for stuck in unfinished:  # a page that never takes it: go on regardless
                stuck.cancel()
            await asyncio.gather(self._sender, return_exceptions=True)
            self._sender = None
        while not self._controls.empty():
            control = self._controls.get_nowait()
            if control is not None:
                await self._pages.control(self._meeting_id, control)

    async def aclose(self) -> None:
        for task in (self._resuming, self._giving_up):
            if task is not None:
                task.cancel()
        await asyncio.gather(
            *(t for t in (self._resuming, self._giving_up) if t is not None),
            return_exceptions=True,
        )
        await self.flush()
        self._active = False

    def _apply(self, controls: list[Control]) -> None:
        self._queue(controls)
        self._follow_phase()

    def _queue(self, controls: list[Control]) -> None:
        for control in controls:
            if control in (Control.PAUSE, Control.STOP) and self.silencing_at is None:
                self.silencing_at = loop_seconds()
            self._controls.put_nowait(control)

    def _follow_phase(self) -> None:
        match self.interruption.phase:
            case Phase.STOPPED:
                if self.stopped_at is None:
                    self.stopped_at = loop_seconds()
                self._cancel_resuming()
                self._cancel_giving_up()
                self.stopped.set()
            case Phase.RESUMING:
                self._cancel_giving_up()
                if self._resuming is None:
                    self._resuming = asyncio.create_task(self._resume())
            case Phase.PAUSED:
                self._cancel_resuming()
                if self._giving_up is None:
                    self._giving_up = asyncio.create_task(self._give_up())
            case Phase.PLAYING | Phase.DUCKED:
                self._cancel_giving_up()

    async def _resume(self) -> None:
        free = await self._floor.wait_free(self._floor_gap_s, self._floor_wait_s)
        self._resuming = None
        if free:
            self._apply(self.interruption.resumed())
        else:
            self._apply(self.interruption.stop(StopReason.FLOOR_TAKEN))

    async def _give_up(self) -> None:
        await asyncio.sleep(self._decide_within_s)
        self._giving_up = None
        self._apply(self.interruption.stop(StopReason.UNDECIDED))

    def _cancel_resuming(self) -> None:
        if self._resuming is not None:
            self._resuming.cancel()
            self._resuming = None

    def _cancel_giving_up(self) -> None:
        if self._giving_up is not None:
            self._giving_up.cancel()
            self._giving_up = None

    async def _send_controls(self) -> None:
        while (control := await self._controls.get()) is not None:
            await self._pages.control(self._meeting_id, control)
