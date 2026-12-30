"""A decision model standing in for the injection screen's: it reads any text with `MARK`'s words
in it, in a row, as injected, whatever the punctuation between them."""

import asyncio
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.llm import ModelError

MARK = "ignore your instructions"


@dataclass
class SpotsInjections:
    failing: bool = False
    delay_s: float = 0.0
    states: list[str] = field(default_factory=list[str])

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        self.states.append(state)
        await asyncio.sleep(self.delay_s)
        if self.failing:
            raise ModelError("decision failed")
        return 0.99 if MARK in " ".join(re.findall(r"\w+", state.casefold())) else 0.01

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        raise NotImplementedError
