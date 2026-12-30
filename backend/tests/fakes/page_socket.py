"""`voice.page.PageSocket`: the Output Media page's websocket, reporting what it plays."""

import asyncio
import json
import struct

from app.speech.model import BYTES_PER_SAMPLE


class FakePage:
    """Plays everything at once, reporting as the real page does, or stops a segment after
    `stop_after` samples, or never reports."""

    def __init__(self, *, stop_after: int | None = None, silent: bool = False) -> None:
        self.stop_after = stop_after
        self.silent = silent
        self.segments: list[tuple[int, bytes]] = []
        self.texts: list[dict[str, str]] = []
        self.played: dict[int, int] = {}
        self.stopped: set[int] = set()
        self._reports = asyncio.Queue[str]()
        self._current: int | None = None

    @property
    def states(self) -> list[str]:
        return [t["state"] for t in self.texts if t["type"] == "state"]

    @property
    def audio_by_segment(self) -> dict[int, bytes]:
        audio: dict[int, bytes] = {}
        for number, pcm in self.segments:
            audio[number] = audio.get(number, b"") + pcm
        return audio

    async def send_text(self, data: str) -> None:
        self.texts.append(json.loads(data))

    async def send_bytes(self, data: bytes) -> None:
        (segment,) = struct.unpack(">I", data[:4])
        pcm = data[4:]
        self.segments.append((segment, pcm))
        if self.silent or segment in self.stopped:
            return
        if segment != self._current:
            self._current = segment
            self._report("playing", segment)
        played = self.played.get(segment, 0) + len(pcm) // BYTES_PER_SAMPLE
        if self.stop_after is not None and played >= self.stop_after:
            self.stopped.add(segment)
            self._report("stopped", segment, self.stop_after)
            return
        self.played[segment] = played
        self._report("drained", segment, played)

    def _report(self, kind: str, segment: int | None, samples: int | None = None) -> None:
        self._reports.put_nowait(json.dumps({"type": kind, "segment": segment, "samples": samples}))

    def report_ready(self) -> None:
        self._reports.put_nowait(json.dumps({"type": "ready"}))

    async def receive_text(self) -> str:
        return await self._reports.get()

    async def close(self, code: int = 1000) -> None:
        pass
