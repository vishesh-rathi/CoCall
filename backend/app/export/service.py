"""Exports of a meeting's Transcript, bounded in what they cost (security review F2).

Making a Transcript readable sends all of it through the model, so each download is a paid
pass over the whole call. `Exports` keeps the last few made, for a while, keyed by the meeting,
the Transcript exactly as it stands and the options: downloading the same export again, or in
another format, costs nothing. Only exports that need the model count towards
`ExportLimits.per_minute` for the meeting.

Exports of one meeting are prepared one at a time, so several clicks at once make one model
pass, not several. What is kept lives in this process's memory only, for at most
`ExportLimits.kept_for_s`, and is never served past the access check every request makes.
"""

import hashlib
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from app.core import tracing
from app.core.locks import KeyedLocks
from app.core.rate_limit import RateLimitedError, RateLimiter
from app.export.cleaning import prepare_export
from app.export.model import ExportOptions, MeetingDetails, TranscriptExport
from app.llm import Model
from app.transcript.model import MeetingId, Transcript

log = logging.getLogger(__name__)

_MINUTE_S = 60.0

type _Key = tuple[MeetingId, ExportOptions, str]


@dataclass(frozen=True, slots=True)
class ExportLimits:
    per_minute: int = 5
    """Exports of one meeting a minute that need the model; one already kept doesn't count."""
    kept: int = 16
    """Exports kept at most, across meetings; the least recently used goes first."""
    kept_for_s: float = 1_800.0
    """How long an export is kept after it was made."""


class TooManyExportsError(RateLimitedError):
    """The meeting's Transcript was exported `ExportLimits.per_minute` times this minute."""

    def __init__(self, retry_after_s: float) -> None:
        super().__init__("Too many exports", retry_after_s)


class Exports:
    def __init__(
        self,
        model: Model,
        limits: ExportLimits = ExportLimits(),
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._model = model
        self._limits = limits
        self._clock = clock
        self._rate = RateLimiter(limits.per_minute, _MINUTE_S, clock=clock)
        self._kept: OrderedDict[_Key, tuple[float, TranscriptExport]] = OrderedDict()
        self._preparing = KeyedLocks[MeetingId]()

    async def prepare(
        self,
        meeting_id: MeetingId,
        transcript: Transcript,
        details: MeetingDetails,
        options: ExportOptions,
        *,
        exported_at: datetime,
    ) -> TranscriptExport:
        """The readable Transcript, as `prepare_export` makes it. Raises TooManyExportsError
        past the meeting's limit, and ModelError if the model can't make it. One the model made
        only partly is served but not kept, so downloading it again completes it."""
        key = (meeting_id, options, _fingerprint(transcript, options))
        async with self._preparing.for_key(meeting_id):
            export = self._kept_export(key)
            if export is None:
                if not self._rate.try_acquire(meeting_id):
                    log.warning("Refused an export of meeting %s: too many", meeting_id)
                    raise TooManyExportsError(self._rate.retry_after(meeting_id))
                with tracing.operation(
                    "export-transcript",
                    meeting_id=meeting_id,
                    metadata={"utterances": len(transcript.utterances)},
                ) as traced:
                    export = await prepare_export(
                        transcript, details, options, self._model, exported_at=exported_at
                    )
                    traced.output({"entries": len(export.entries), "uncleaned": export.uncleaned})
                if not export.uncleaned:
                    self._keep(key, export)
        # The details (an ended call, a renamed Owner) and the time are as of this request.
        return replace(export, details=details, exported_at=exported_at)

    def _kept_export(self, key: _Key) -> TranscriptExport | None:
        self._forget_old()
        kept = self._kept.get(key)
        if kept is None:
            return None
        self._kept.move_to_end(key)
        return kept[1]

    def _keep(self, key: _Key, export: TranscriptExport) -> None:
        self._kept[key] = (self._clock(), export)
        self._kept.move_to_end(key)
        while len(self._kept) > self._limits.kept:
            self._kept.popitem(last=False)

    def _forget_old(self) -> None:
        since = self._clock() - self._limits.kept_for_s
        for key in [k for k, (made_at, _) in self._kept.items() if made_at <= since]:
            del self._kept[key]


def _fingerprint(transcript: Transcript, options: ExportOptions) -> str:
    """Everything of the Transcript an export reads: any change to it, a late Utterance or one
    filled in afterwards, makes a different export."""
    read = [
        [
            u.participant.name,
            u.started_at.isoformat(),
            u.language,
            [u.text_in(script) for script in options.scripts],
        ]
        for u in transcript.utterances
    ]
    return hashlib.sha256(json.dumps(read, ensure_ascii=False).encode()).hexdigest()
