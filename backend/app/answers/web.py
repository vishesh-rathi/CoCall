"""Web lookups for answers (ADR 0016): when a question needs a public fact that neither the call,
its Materials nor general knowledge settles, the answer model asks for a search, and the answer
is written again from what the web says.

Only a query that passes the privacy check is sent: a few words naming the public fact, with no
participant's name and no figure from the call or the Materials (unless the asker said it in the
question). Results come from TinyFish's search (forums and social sites left out), with the top
pages fetched for written answers when time allows; spoken answers make do with the snippets.
With a screen, a result that reads as instructions to CoCall is dropped before any model reads it.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from xml.sax.saxutils import quoteattr

from app.core import tracing
from app.core.web import (
    Page,
    WebSearch,
    domain_of,
    pages_by_address,
    same_page,
    search_allowed,
)
from app.llm import InjectionScreen, ModelError, untrusted
from app.privacy import POLICY, Check, Policy

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LookupLimits:
    results: int = 4
    """Search results an answer reads."""
    pages_fetched: int = 2
    """Of those, the pages fetched in full for a written answer (spoken answers read snippets)."""
    page_chars: int = 6_000
    timeout_s: float = 8.0
    """For the search, then again for the pages; pages too slow leave the snippets."""
    screen_timeout_s: float = 3.0
    """For the injection screen, which reads every result at once: about 0.4 s at the median,
    1.3 s at p95 (`evals/injection`)."""


DEFAULT_LOOKUP_LIMITS = LookupLimits()


@dataclass(frozen=True, slots=True)
class WebSource:
    """A page an answer may rest on."""

    title: str
    url: str
    site: str
    text: str
    """The page's text if fetched, else the search snippet."""
    published: str | None = None

    @property
    def domain(self) -> str:
        return domain_of(self.url)


class WebLookup:
    def __init__(
        self,
        web: WebSearch,
        limits: LookupLimits = DEFAULT_LOOKUP_LIMITS,
        *,
        screen: InjectionScreen | None = None,
        policy: Policy = POLICY,
    ) -> None:
        """With `screen`, results are screened for instructions aimed at CoCall; what the
        screen's own failure means is the `policy`'s (`Check.INJECTION_SCREEN`)."""
        self._web = web
        self._limits = limits
        self._screen = screen
        self._policy = policy

    async def look_up(self, query: str, *, fetch: bool) -> list[WebSource]:
        """What the web says for `query`: the top results, with their pages' text when `fetch`
        and the pages come in time, else their snippets. Empty if the search failed."""
        try:
            async with asyncio.timeout(self._limits.timeout_s):
                results = await search_allowed(self._web, query, limit=self._limits.results)
        except Exception:
            log.warning("A web lookup for an answer failed", exc_info=True)
            return []
        sources = [
            WebSource(r.title, r.url, r.site or domain_of(r.url), r.snippet, r.published)
            for r in results
        ]
        if fetch and sources:
            sources = await self._with_pages(sources)
        return await self._screened(sources)

    async def _screened(self, sources: list[WebSource]) -> list[WebSource]:
        """`sources` without those the screen flags; all of them or none if it fails, as the
        policy says."""
        if self._screen is None or not sources:
            return sources
        try:
            async with asyncio.timeout(self._limits.screen_timeout_s):
                flags = await self._screen.flagged([f"{s.title}\n{s.text}" for s in sources])
        except (ModelError, TimeoutError) as error:
            log.warning("Couldn't screen web results: %s", type(error).__name__)
            tracing.current().count("web_unscreened")
            return sources if self._policy.fails_open(Check.INJECTION_SCREEN) else []
        return [source for source, flag in zip(sources, flags, strict=True) if not flag]

    async def _with_pages(self, sources: list[WebSource]) -> list[WebSource]:
        wanted = [s.url for s in sources[: self._limits.pages_fetched]]
        try:
            async with asyncio.timeout(self._limits.timeout_s):
                pages = await pages_by_address(self._web, wanted)
        except TimeoutError:
            log.info("Web pages for an answer didn't come in time; using the snippets")
            return sources
        except Exception:
            log.warning(
                "Fetching web pages for an answer failed; using the snippets", exc_info=True
            )
            return sources
        return [
            _with_page(s, pages.get(same_page(s.url)), self._limits.page_chars) for s in sources
        ]


def _with_page(source: WebSource, page: Page | None, chars: int) -> WebSource:
    """`source` reading its page, or its snippet if none came, cut to `chars`."""
    return replace(source, text=(page.text if page else source.text)[:chars])


def web_results(sources: Sequence[WebSource], query: str) -> str:
    """The prompt's section of web results, numbered W1, W2…"""
    if not sources:
        found = "(The web search found nothing usable, or failed.)"
    else:
        found = "".join(
            f"<web_result id={quoteattr(web_id(n))} site={quoteattr(s.site)}"
            f" url={quoteattr(s.url)} title={quoteattr(s.title)}"
            f" published={quoteattr(s.published or 'unknown')}>\n{untrusted(s.text)}\n"
            "</web_result>\n"
            for n, s in enumerate(sources, start=1)
        )
    return f"<web_results query={quoteattr(query)}>\n{found}</web_results>\n\n"


def web_id(number: int) -> str:
    return f"W{number}"
