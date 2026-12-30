"""Stand-ins for the decision models at their adapter boundary, and the web pages the Verifier's
tests judge (the web search itself is `tests.fakes.web.FakeWeb`)."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from app.core.web import Page, SearchResult
from app.llm import ModelError


@dataclass
class FixedDecisions:
    """Answers every yes/no question with `p` and every choice with `choices`."""

    p: float = 1.0
    choices: Mapping[str, float] = field(
        default_factory=lambda: {"confidential": 1.0, "public_checkable": 0.0, "not_checkable": 0.0}
    )
    failing: bool = False
    states: list[str] = field(default_factory=list[str])

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        self._record(state)
        return self.p

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        self._record(state)
        return self.choices

    def _record(self, state: str) -> None:
        self.states.append(state)
        if self.failing:
            raise ModelError("decision failed")


PUBLIC = {"confidential": 0.01, "public_checkable": 0.97, "not_checkable": 0.02}


RBI = SearchResult(
    "Monetary policy", "Repo rate…", "https://www.rbi.org.in/policy", "rbi.org.in", None
)
RBI_PAGE = Page(
    RBI.url, "On 5 Dec 2026 the MPC kept the policy repo rate at 6.25 per cent.", "2026-12-05"
)
