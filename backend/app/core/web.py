"""The web as answers and the Verifier both use it: searching and fetching pages, which sites are
never searched or cited (forums and social media, where anyone can write anything), and when two
links are one page."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class SearchResult:
    title: str
    snippet: str
    url: str
    site: str
    published: str | None


@dataclass(frozen=True, slots=True)
class Page:
    url: str
    text: str
    published: str | None


class WebSearchError(RuntimeError):
    """A search or fetch failed for now (unreachable, refused, garbled): tried again later."""


class WebLimitReachedError(WebSearchError):
    """A plan limit or allowance is reached: never retried, so a Claim's web Finding is then
    Unverifiable (ticket 28)."""


class WebSearch(Protocol):
    """Search and fetch: `tinyfish.TinyFish`. Both raise WebSearchError."""

    async def search(self, query: str, *, exclude_domains: Sequence[str]) -> list[SearchResult]: ...

    async def fetch(self, urls: Sequence[str]) -> list[Page]:
        """The pages that could be fetched; the rest are left out."""
        ...


EXCLUDED_DOMAINS = (
    "reddit.com",
    "quora.com",
    "x.com",
    "twitter.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "youtube.com",
    "tiktok.com",
    "pinterest.com",
    "medium.com",
    "stackexchange.com",
    "stackoverflow.com",
)


def domain_of(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def excluded(url: str) -> bool:
    domain = domain_of(url)
    return any(domain == d or domain.endswith("." + d) for d in EXCLUDED_DOMAINS)


def same_page(url: str) -> str:
    """`url` without what doesn't change the page: scheme, `www.`, fragment, trailing slash."""
    parts = urlsplit(url)
    return f"{domain_of(url)}{parts.path.rstrip('/')}?{parts.query}"


async def search_allowed(web: WebSearch, query: str, *, limit: int) -> list[SearchResult]:
    """The first `limit` results for `query` from sites that may be cited."""
    found = await web.search(query, exclude_domains=EXCLUDED_DOMAINS)
    return [r for r in found if not excluded(r.url)][:limit]


async def pages_by_address(web: WebSearch, urls: Sequence[str]) -> dict[str, Page]:
    """The pages of `urls` that have text and may be cited, by `same_page`: a fetched page may
    report its URL redirected or normalised."""
    pages = await web.fetch(urls)
    return {same_page(p.url): p for p in pages if p.text and not excluded(p.url)}
