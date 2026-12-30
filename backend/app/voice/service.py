"""Voice for every meeting in the process (ADR 0015): one object for the app to wire.

Inside, three parts share each meeting's floor: listening (`VoiceListening`: the Wake Phrase and
the end of a question, from what `speech` hears), answering (`VoiceAnswers`: spoken answers,
interruptions, mute) and the page (`VoicePages`: the Output Media page's socket). Questions are
answered in `background`, so the speech pipeline never waits for an answer.
"""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from functools import partial

import anyio.abc

from app.core.background import in_background
from app.core.lifetimes import MeetingLifetimes
from app.core.meeting_lookups import MeetingFlag
from app.core.rate_limit import RateLimiter
from app.speech.model import SpeechListener
from app.transcript.live import Live
from app.transcript.model import MeetingId
from app.voice.answering import (
    DEFAULT_ANSWER_TIMING,
    AnswerTiming,
    MeetingChat,
    Record,
    SpokenAnswers,
    Synthesis,
    VoiceAnswers,
)
from app.voice.floor import Floor
from app.voice.listening import (
    DEFAULT_VOICE_TIMING,
    SpeaksToAgent,
    VoiceListening,
    VoiceTiming,
)
from app.voice.page import PageReport, PageSocket, VoicePages, VoiceState, tone_pcm
from app.voice.phrases import Phrases

_TEST_TONE_S = 2.0
_TEST_TONE_SEGMENT = 1
_TONE_FRAME_BYTES = 3_200
"""100 ms of 16 kHz PCM per frame, as the Agent's speech arrives."""


class Voice:
    def __init__(
        self,
        *,
        answers: SpokenAnswers,
        tts: Synthesis,
        chat: MeetingChat,
        record: Record,
        voice_on: MeetingFlag,
        per_meeting: RateLimiter,
        per_sender: RateLimiter,
        notices: RateLimiter | None = None,
        speaks_to_agent: SpeaksToAgent | None = None,
        background: anyio.abc.TaskGroup,
        lifetimes: MeetingLifetimes,
        listening_timing: VoiceTiming = DEFAULT_VOICE_TIMING,
        answer_timing: AnswerTiming = DEFAULT_ANSWER_TIMING,
    ) -> None:
        """`per_meeting`, `per_sender` and `notices` (how often a meeting is told it is over them)
        are shared with chat Invocations, so the limits count both; `speaks_to_agent` judges
        whether a name with no pause after it calls the Agent (without it, none does); `record`
        stores the Agent's answers as heard (`ingest.Recorder.accept`). What each meeting keeps
        (floor, tile, voice mute, warm voices) goes once `lifetimes` says it is over."""
        self._get_ready = partial(in_background, background, answers.get_ready)
        self._states = Live[VoiceState]()
        self._pages = VoicePages(
            on_report=self._page_reported, on_state=self._states.publish, lifetimes=lifetimes
        )
        self._answers = VoiceAnswers(
            answers=answers,
            tts=tts,
            pages=self._pages,
            chat=chat,
            record=record,
            floor=self._floor,
            phrases=Phrases(tts.synthesize, background),
            per_meeting=per_meeting,
            notices=notices,
            timing=answer_timing,
            lifetimes=lifetimes,
        )
        self._listening = VoiceListening(
            voice_on=voice_on,
            on_invocation=partial(in_background, background, self._answers.handle),
            on_listening=partial(in_background, background, self._answers.show_listening),
            overheard=self._answers.hear,
            on_taken_back=self._answers.withdraw,
            on_too_many=partial(in_background, background, self._answers.say_too_many),
            per_sender=per_sender,
            speaks_to_agent=speaks_to_agent,
            timing=listening_timing,
            lifetimes=lifetimes,
        )

    async def listen(self, meeting_id: MeetingId) -> SpeechListener | None:
        """What hears the meeting's speech as it is said, or None if its voice is off: a
        `speech.Listen`."""
        return await self._listening.listen(meeting_id)

    async def serve_page(self, meeting_id: MeetingId, socket: PageSocket) -> None:
        """Make `socket` the meeting's page until it disconnects (see `VoicePages.serve`)."""
        await self._pages.serve(meeting_id, socket)

    async def mute(self, meeting_id: MeetingId, muted: bool) -> None:
        """Muted, the Agent stops speaking at once and ignores spoken Invocations until unmuted;
        it still answers in chat."""
        self._listening.mute(meeting_id, muted)
        await self._answers.mute(meeting_id, muted)

    def is_muted(self, meeting_id: MeetingId) -> bool:
        return self._answers.is_muted(meeting_id)

    def state(self, meeting_id: MeetingId) -> VoiceState:
        """What the page's tile shows now."""
        return self._pages.state(meeting_id)

    def subscribe(
        self, meeting_id: MeetingId
    ) -> AbstractAsyncContextManager[AsyncIterator[VoiceState]]:
        """Each state the tile shows from now on."""
        return self._states.subscribe(meeting_id)

    async def play_test_tone(self, meeting_id: MeetingId) -> bool:
        """Two seconds of a soft tone through the meeting's page; False if no page is there."""
        tone = tone_pcm(_TEST_TONE_S)
        for start in range(0, len(tone), _TONE_FRAME_BYTES):
            frame = tone[start : start + _TONE_FRAME_BYTES]
            if not await self._pages.play(meeting_id, _TEST_TONE_SEGMENT, frame):
                return False
        return True

    # Pages, answers and listening refer to one another; these reach a part built after its user.

    async def _page_reported(self, meeting_id: MeetingId, report: PageReport) -> None:
        if report.kind == "ready":
            self._get_ready(meeting_id)
        await self._answers.on_report(meeting_id, report)

    def _floor(self, meeting_id: MeetingId) -> Floor:
        return self._listening.floor(meeting_id)
