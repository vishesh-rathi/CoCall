"""GivingWay on its own: the controls it sends the page, in order, none lost."""

import asyncio
from uuid import uuid4

from app.voice.floor import Floor
from app.voice.giving_way import GivingWay
from app.voice.interruptions import Interruption, InterruptionTiming, StopReason
from app.voice.page import Control


class SlowPage:
    """A page whose socket takes a while to take each control, as under backpressure."""

    def __init__(self) -> None:
        self.sent: list[Control] = []
        self.sending = asyncio.Event()

    async def control(self, meeting_id: object, control: Control) -> None:
        self.sending.set()
        await asyncio.sleep(0.05)
        self.sent.append(control)


async def test_a_stop_already_on_its_way_to_the_page_is_still_sent_when_flushed() -> None:
    """A mute's STOP taken off the queue and half-sent must not be dropped by the flush that
    follows it, or the Agent goes on talking until its audio runs out."""
    page = SlowPage()
    giving_way = GivingWay(
        Interruption(InterruptionTiming()),
        page,  # type: ignore[arg-type]
        uuid4(),
        Floor(),
        floor_gap_s=0.3,
        floor_wait_s=6.0,
        decide_within_s=2.0,
    )
    giving_way.start()
    giving_way.stop(StopReason.MUTED)
    await page.sending.wait()  # the sender has the STOP and is sending it

    await giving_way.flush()

    assert page.sent == [Control.STOP]
