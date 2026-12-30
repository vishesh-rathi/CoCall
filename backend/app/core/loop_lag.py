"""How late the event loop runs (ADR 0023): it carries every meeting's live audio, so anything
that holds it (detection on a long Transcript, a slow mask) shows up here first.

`sample_loop_lag` sleeps `SAMPLE_EVERY_S` at a time and measures how much later than asked it
woke. Once a minute it logs the median and 99th percentile of the samples taken while a
meeting was live; a minute with none logs nothing.
"""

import logging
import statistics
from collections.abc import Callable
from typing import NoReturn

import anyio

log = logging.getLogger(__name__)

SAMPLE_EVERY_S = 0.5
"""Each wake-up costs asyncio about 0.25 ms of CPU here, so ten a second would cost 0.25% of a
core idle; two cost 0.06%. A stall shows only if it spans a wake-up, so shorter ones are
sampled, not all seen: over a minute's 120 samples that still shows a loop held often."""
REPORT_EVERY_S = 60.0


async def sample_loop_lag(
    live: Callable[[], bool],
    *,
    every_s: float = SAMPLE_EVERY_S,
    report_every_s: float = REPORT_EVERY_S,
) -> NoReturn:
    lags_ms: list[float] = []
    reported = anyio.current_time()
    while True:
        asked = anyio.current_time() + every_s
        await anyio.sleep(every_s)
        woke = anyio.current_time()
        if live():
            lags_ms.append(max(0.0, (woke - asked) * 1000))
        if woke - reported < report_every_s:
            continue
        if len(lags_ms) >= 2:
            cuts = statistics.quantiles(lags_ms, n=100)
            log.info(
                "Event loop lag while live: p50 %.1f ms, p99 %.1f ms (%d samples)",
                statistics.median(lags_ms),
                cuts[98],
                len(lags_ms),
            )
        lags_ms.clear()
        reported = woke
