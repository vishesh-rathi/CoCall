"""Whether a sentence that opens with the Agent's name, with no pause written after it, speaks to
the Agent or about it.

"CoCall, …" and "Hey CoCall …" always call it (`voice.wake`). But the comma is Saaras's guess at
a pause, often missing ("CoCall can you hear me", "को कॉल तो ये बिल पास हो गया था क्या?"), and
without it the same words may only mention the Agent ("CoCall is great"). A decision model reads
the whole sentence and tells the two apart, in any language.

It runs only for such sentences, once they are over. If it fails or is slow, a sentence written
as a question is answered and any other is left: speaking up unasked, in front of a client, is
the worse mistake.
"""

import asyncio
import logging
from dataclasses import dataclass

from app.llm import DecisionModel, ModelError

log = logging.getLogger(__name__)

_INSTRUCTIONS = """CoCall is an AI assistant taking part in a live business call. People get its
attention by saying its name first, like a colleague's ("CoCall, what did we agree?").
Speech-to-text wrote the sentence below, imperfectly: it often drops the comma after the name and
the question mark at the end, mishears or drops small words such as "you", writes any language in
any script, and may hear the name CoCall as "call" or "co call". So "CoCall can speak Gujarati",
in any language, is most likely "CoCall, can you speak Gujarati?" misheard. Decide whether the
speaker is talking TO CoCall: asking it something, asking whether it can do something, telling it
to do something, or greeting it. They are not if they are telling the other people something about
CoCall (what it did, will do or is like), or talking about a phone or video call."""

_QUESTION_MARKS = ("?", "\N{ARABIC QUESTION MARK}")


@dataclass(frozen=True, slots=True)
class AddressLimits:
    threshold: float = 0.3
    """The judge's probability from which the sentence speaks to the Agent, measured on Gemini
    Decision 2 (`backend/evals/addressing`)."""
    wait_s: float = 2.0
    """The longest the asker waits for the judge; it usually takes about half a second."""


class AddressJudge:
    def __init__(self, judge: DecisionModel, limits: AddressLimits = AddressLimits()) -> None:
        self._judge = judge
        self._limits = limits

    async def speaks_to_agent(self, sentence: str) -> bool:
        """Whether `sentence`, opening with the Agent's name, is said to it. Never raises."""
        try:
            async with asyncio.timeout(self._limits.wait_s):
                return await self.probability(sentence) >= self._limits.threshold
        except (ModelError, TimeoutError):
            asks = sentence.rstrip().endswith(_QUESTION_MARKS)
            log.warning(
                "Couldn't judge whether a sentence speaks to the Agent; %s",
                "answering it, as it asks something" if asks else "leaving it",
            )
            return asks

    async def probability(self, sentence: str) -> float:
        return await self._judge.probability(
            task="judge-addressed",
            state=f"The sentence:\n{sentence}",
            instructions=_INSTRUCTIONS,
            true="the speaker is talking to CoCall",
            false="the speaker is talking about it, or about a call, to others",
        )
