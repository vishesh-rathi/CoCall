"""`WebSearch` (the Verifier's, which the answers' web lookup also accepts), standing in for
TinyFish."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.core.web import (
    EXCLUDED_DOMAINS,
    Page,
    SearchResult,
    WebLimitReachedError,
    WebSearchError,
    same_page,
)

RBI = SearchResult(
    "Monetary policy statement",
    "The repo rate stands at 5.25 per cent.",
    "https://www.rbi.org.in/policy",
    "Reserve Bank of India",
    "05-Dec-2026",
)


@dataclass
class FakeWeb:
    """Finds `results` for any query and fetches those of `pages` asked for (the same page,
    with or without `www.`). `limited` and `down` refuse searches as TinyFish does; a
    `slow_fetch` outlasts any lookup's patience."""

    results: list[SearchResult] = field(default_factory=list[SearchResult])
    pages: list[Page] = field(default_factory=list[Page])
    limited: bool = False
    down: bool = False
    slow_fetch: bool = False
    queries: list[str] = field(default_factory=list[str])
    fetched: list[list[str]] = field(default_factory=list[list[str]])

    async def search(self, query: str, *, exclude_domains: Sequence[str]) -> list[SearchResult]:
        assert set(EXCLUDED_DOMAINS) <= set(exclude_domains)
        self.queries.append(query)
        if self.limited:
            raise WebLimitReachedError("TinyFish limit reached (429)")
        if self.down:
            raise WebSearchError("TinyFish unreachable")
        return list(self.results)

    async def fetch(self, urls: Sequence[str]) -> list[Page]:
        self.fetched.append(list(urls))
        if self.slow_fetch:
            await asyncio.sleep(5)
        wanted = {same_page(url) for url in urls}
        return [page for page in self.pages if same_page(page.url) in wanted]
