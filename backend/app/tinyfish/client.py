"""The only TinyFish adapter: Search and Fetch for web checks (ADR 0012).

The plan's allowances are kept here, before TinyFish refuses: searches past the per-minute rate
wait their turn (up to the timeout), and once the day's fetches are spent every call fails fast
until the next UTC day. A reached limit, ours or TinyFish's (402, 429), raises WebLimitReachedError
and the Verifier records that Claim's web Finding Unverifiable; any other failure raises
WebSearchError and the check is tried again later.
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Self
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.logs import shape_of
from app.core.rate_limit import RateLimiter
from app.core.web import Page, SearchResult, WebLimitReachedError, WebSearchError

log = logging.getLogger(__name__)

_SEARCH_URL = "https://api.search.tinyfish.ai"
_FETCH_URL = "https://api.fetch.tinyfish.ai"
_LIMITED = {402, 429}
_MINUTE_S = 60.0
_TIMEOUT_S = 30.0


class _Result(BaseModel):
    title: str = ""
    snippet: str = ""
    url: str
    site_name: str = ""
    date: str | None = None


class _Search(BaseModel):
    results: list[_Result]


class _Fetched(BaseModel):
    url: str
    text: str | None = None
    published_date: str | None = None


class _Fetch(BaseModel):
    results: list[_Fetched]


class TinyFish:
    def __init__(
        self,
        http: httpx.AsyncClient,
        api_key: str,
        *,
        searches_per_minute: int,
        fetches_per_day: int,
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._searches = RateLimiter(searches_per_minute, _MINUTE_S)
        self._fetches_per_day = fetches_per_day
        self._fetch_day = _today()
        self._fetched_today = 0

    @classmethod
    def from_settings(cls, http: httpx.AsyncClient, settings: Settings) -> Self:
        return cls(
            http,
            settings.tinyfish_api_key.get_secret_value(),
            searches_per_minute=settings.tinyfish_searches_per_minute,
            fetches_per_day=settings.tinyfish_fetches_per_day,
        )

    async def search(self, query: str, *, exclude_domains: Sequence[str]) -> list[SearchResult]:
        self._ensure_fetches_left()  # a search whose pages can't be fetched is wasted
        await self._await_search_allowance()
        params = {"query": query, "exclude_domains": ",".join(exclude_domains)}
        found = _parsed(_Search, await self._call("GET", _SEARCH_URL, params=params))
        return [
            SearchResult(r.title, r.snippet, r.url, r.site_name, r.date)
            for r in found.results
            if _is_web(r.url)
        ]

    async def fetch(self, urls: Sequence[str]) -> list[Page]:
        urls = [url for url in urls if _is_web(url)]
        if not urls:
            return []
        self._spend_fetches(len(urls))
        body = {
            "urls": urls,
            "format": "markdown",
            "per_url_timeout_ms": int(_TIMEOUT_S * 1000 / 2),
        }
        fetched = _parsed(_Fetch, await self._call("POST", _FETCH_URL, json=body))
        return [
            Page(r.url, r.text, r.published_date)
            for r in fetched.results
            if r.text and _is_web(r.url)
        ]

    async def _await_search_allowance(self) -> None:
        waited = 0.0
        while not self._searches.try_acquire("search"):
            wait = self._searches.retry_after("search")
            if waited + wait > _TIMEOUT_S:
                raise WebLimitReachedError("TinyFish search rate reached")
            await asyncio.sleep(wait)
            waited += wait

    def _ensure_fetches_left(self, count: int = 1) -> None:
        if (today := _today()) != self._fetch_day:
            self._fetch_day, self._fetched_today = today, 0
        if self._fetched_today + count > self._fetches_per_day:
            raise WebLimitReachedError("TinyFish's daily fetch allowance is spent")

    def _spend_fetches(self, count: int) -> None:
        self._ensure_fetches_left(count)
        self._fetched_today += count

    async def _call(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        json: Mapping[str, object] | None = None,
    ) -> bytes:
        if not self._api_key:
            raise WebSearchError("TINYFISH_API_KEY is not set")
        try:
            response = await self._http.request(
                method,
                url,
                params=params,
                json=json,
                headers={"X-API-Key": self._api_key},
                timeout=_TIMEOUT_S,
            )
        except httpx.HTTPError as error:
            raise WebSearchError(f"TinyFish unreachable: {error}") from error
        if response.status_code in _LIMITED:
            log.warning("TinyFish limit reached (%s)", response.status_code)
            raise WebLimitReachedError(f"TinyFish limit reached ({response.status_code})")
        if response.status_code != 200:
            raise WebSearchError(f"TinyFish refused ({response.status_code})")
        return response.content


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def _parsed[T: BaseModel](schema: type[T], content: bytes) -> T:
    try:
        return schema.model_validate_json(content)
    except ValidationError as error:
        raise WebSearchError(f"Unexpected TinyFish response: {shape_of(error)}") from None


def _is_web(url: str) -> bool:
    """An http(s) address with a host: the Panel links to these, so nothing else (`javascript:`,
    `data:`) gets that far (security review F12)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)
