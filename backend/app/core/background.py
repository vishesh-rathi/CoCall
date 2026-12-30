"""Work started in the app's background task group rather than awaited."""

import logging
from collections.abc import Awaitable, Callable

import anyio.abc

log = logging.getLogger(__name__)


def in_background[*Args](
    background: anyio.abc.TaskGroup, work: Callable[[*Args], Awaitable[object]], *args: *Args
) -> None:
    """Start `work(*args)` in `background`, its failure logged and contained: an escaping error
    would cancel the app's whole background task group."""

    async def contained() -> None:
        try:
            await work(*args)
        except Exception:
            log.exception("Background work %s failed", getattr(work, "__qualname__", work))

    background.start_soon(contained)
