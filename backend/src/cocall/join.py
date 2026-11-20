"""Send the Agent into a meeting and log each participant's audio: `python -m cocall.join <url>`.

Serves the Recall ingest websocket in-process, so `public_base_url` must reach this machine
(for example through a tunnel) for Recall to stream audio to it.
"""

import argparse
import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Generator

import uvicorn

from cocall.api import audio_ingest_url, create_app
from cocall.config import get_settings
from cocall.recall import BotId, BotStatus, RecallClient

type StatusHandler = Callable[[BotStatus], Awaitable[None]]

logger = logging.getLogger(__name__)


async def attend(
    recall: RecallClient,
    meeting_url: str,
    audio_ingest_url: str,
    *,
    on_status: StatusHandler,
    poll_interval_s: float = 2.0,
) -> None:
    """Send the bot in and report each status change until it is done; cancelling makes it leave."""
    bot_id = await recall.create_bot(meeting_url=meeting_url, audio_ingest_url=audio_ingest_url)
    follower = _StatusFollower(recall, bot_id, on_status)
    try:
        await follower.until_done(poll_interval_s)
    except asyncio.CancelledError:
        if follower.still_in_meeting:
            await recall.leave(bot_id)
        raise


class _StatusFollower:
    def __init__(self, recall: RecallClient, bot_id: BotId, on_status: StatusHandler) -> None:
        self._recall = recall
        self._bot_id = bot_id
        self._on_status = on_status
        self._last: BotStatus | None = None

    @property
    def still_in_meeting(self) -> bool:
        return self._last is None or self._last.phase not in ("leaving", "done")

    async def until_done(self, poll_interval_s: float) -> None:
        while True:
            status = await self._recall.bot_status(self._bot_id)
            if status != self._last:
                self._last = status
                await self._on_status(status)
            if status.phase == "done":
                return
            await asyncio.sleep(poll_interval_s)


class _EmbeddedServer(uvicorn.Server):
    # Leave Ctrl-C to asyncio.run, which cancels attend() so the bot leaves before shutdown.
    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield


async def _print_status(status: BotStatus) -> None:
    reason = f" ({status.sub_code})" if status.sub_code else ""
    logger.info("bot %s: %s%s", status.phase, status.code, reason)


async def _join(meeting_url: str, port: int) -> None:
    settings = get_settings()
    server = _EmbeddedServer(uvicorn.Config(create_app(), host="0.0.0.0", port=port))
    serving = asyncio.create_task(server.serve())
    try:
        async with RecallClient.from_settings(settings) as recall:
            await attend(recall, meeting_url, audio_ingest_url(settings), on_status=_print_status)
    finally:
        server.should_exit = True
        await serving


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m cocall.join", description=__doc__)
    parser.add_argument("meeting_url", help="Google Meet, Zoom or Teams meeting URL")
    parser.add_argument("--port", type=int, default=8000, help="port for the ingest websocket")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_join(args.meeting_url, args.port))


if __name__ == "__main__":
    main()
