"""Waiting, in async tests, for what background tasks do."""

import asyncio
from collections.abc import Callable

import anyio


async def until(condition: Callable[[], object], within_s: float = 3.0) -> None:
    """Until `condition` holds, checking between turns of the event loop; fails after
    `within_s`."""
    with anyio.fail_after(within_s):
        while not condition():  # noqa: ASYNC110 - background tasks change what it reads
            await asyncio.sleep(0.005)
