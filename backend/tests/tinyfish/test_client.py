"""The TinyFish adapter against its documented HTTP API, faked with respx."""

import json

import httpx
import pytest
import respx

from app.core.web import Page, SearchResult, WebLimitReachedError, WebSearchError
from app.tinyfish import TinyFish, client


@pytest.fixture
async def tinyfish() -> TinyFish:
    return TinyFish(httpx.AsyncClient(), "tf-key", searches_per_minute=30, fetches_per_day=1_000)


@respx.mock
async def test_a_search_sends_the_query_and_exclusions_with_the_key(tinyfish: TinyFish) -> None:
    route = respx.get("https://api.search.tinyfish.ai").mock(
        return_value=httpx.Response(
            200,
            json={
                "query": "RBI repo rate",
                "results": [
                    {
                        "position": 1,
                        "site_name": "rbi.org.in",
                        "title": "Policy",
                        "snippet": "Repo…",
                        "url": "https://rbi.org.in/p",
                        "date": "2026-12-05",
                    }
                ],
            },
        )
    )

    results = await tinyfish.search("RBI repo rate", exclude_domains=["reddit.com", "x.com"])

    assert results == [
        SearchResult("Policy", "Repo…", "https://rbi.org.in/p", "rbi.org.in", "2026-12-05")
    ]
    request = route.calls.last.request
    assert request.headers["X-API-Key"] == "tf-key"
    assert request.url.params["query"] == "RBI repo rate"
    assert request.url.params["exclude_domains"] == "reddit.com,x.com"


@respx.mock
async def test_a_fetch_returns_the_pages_it_could_read(tinyfish: TinyFish) -> None:
    route = respx.post("https://api.fetch.tinyfish.ai").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://a.in", "text": "# Page", "published_date": "2026-01-02"}
                ],
                "errors": [{"url": "https://b.in", "error": "bot_blocked"}],
            },
        )
    )

    pages = await tinyfish.fetch(["https://a.in", "https://b.in"])

    assert pages == [Page("https://a.in", "# Page", "2026-01-02")]
    body = json.loads(route.calls.last.request.content)
    assert (body["urls"], body["format"]) == (["https://a.in", "https://b.in"], "markdown")


@respx.mock
@pytest.mark.parametrize("status", [402, 429])
async def test_a_limit_is_an_error_never_retried(
    tinyfish: TinyFish, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    route = respx.get("https://api.search.tinyfish.ai").mock(
        return_value=httpx.Response(
            status, json={"error": {"code": "RATE_LIMIT_EXCEEDED", "message": "slow down"}}
        )
    )

    with pytest.raises(WebLimitReachedError, match="limit"):
        await tinyfish.search("q", exclude_domains=[])

    assert route.call_count == 1
    assert "TinyFish limit reached" in caplog.text


async def test_without_a_key_nothing_is_sent() -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.get("https://api.search.tinyfish.ai")
        with pytest.raises(WebSearchError, match="TINYFISH_API_KEY"):
            await TinyFish(
                httpx.AsyncClient(), "", searches_per_minute=30, fetches_per_day=1_000
            ).search("q", exclude_domains=[])
    assert not route.called


async def test_once_the_days_fetches_are_spent_nothing_more_is_searched_or_fetched() -> None:
    tinyfish = TinyFish(httpx.AsyncClient(), "tf-key", searches_per_minute=30, fetches_per_day=1)
    with respx.mock(assert_all_called=False) as router:
        router.post("https://api.fetch.tinyfish.ai").mock(
            return_value=httpx.Response(200, json={"results": []})
        )
        search = router.get("https://api.search.tinyfish.ai")
        await tinyfish.fetch(["https://a.in"])

        with pytest.raises(WebLimitReachedError, match="spent"):
            await tinyfish.fetch(["https://b.in"])
        with pytest.raises(WebLimitReachedError, match="spent"):
            await tinyfish.search("q", exclude_domains=[])

    assert not search.called


@respx.mock
async def test_the_next_day_brings_the_fetches_back(monkeypatch: pytest.MonkeyPatch) -> None:
    respx.post("https://api.fetch.tinyfish.ai").respond(json={"results": []})
    monkeypatch.setattr(client, "_today", lambda: "2026-12-22")
    tinyfish = TinyFish(httpx.AsyncClient(), "tf-key", searches_per_minute=30, fetches_per_day=1)
    await tinyfish.fetch(["https://rbi.org.in"])
    with pytest.raises(WebLimitReachedError):
        await tinyfish.fetch(["https://rbi.org.in"])

    monkeypatch.setattr(client, "_today", lambda: "2026-12-23")

    assert await tinyfish.fetch(["https://rbi.org.in"]) == []


@respx.mock
async def test_a_search_that_would_wait_too_long_for_its_turn_is_a_limit_reached() -> None:
    sent = respx.get("https://api.search.tinyfish.ai").respond(json={"results": []})
    tinyfish = TinyFish(httpx.AsyncClient(), "tf-key", searches_per_minute=1, fetches_per_day=9)
    await tinyfish.search("repo rate", exclude_domains=[])

    with pytest.raises(WebLimitReachedError, match="rate"):
        await tinyfish.search("repo rate", exclude_domains=[])
    assert sent.call_count == 1


@respx.mock
async def test_only_http_results_are_kept(tinyfish: TinyFish) -> None:
    def result(url: str) -> dict[str, str]:
        return {"title": "T", "snippet": "S", "url": url, "site_name": "s"}

    urls = ["javascript:alert(1)", "data:text/html,x", "https:///no-host", "http://a.in/p"]
    respx.get("https://api.search.tinyfish.ai").mock(
        return_value=httpx.Response(200, json={"results": [result(url) for url in urls]})
    )

    results = await tinyfish.search("q", exclude_domains=[])

    assert [r.url for r in results] == ["http://a.in/p"]


@respx.mock
async def test_only_http_pages_are_fetched_and_returned(tinyfish: TinyFish) -> None:
    route = respx.post("https://api.fetch.tinyfish.ai").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://a.in", "text": "# A"},
                    {"url": "javascript:alert(1)", "text": "# B"},
                ]
            },
        )
    )

    pages = await tinyfish.fetch(["https://a.in", "javascript:alert(1)"])

    assert [page.url for page in pages] == ["https://a.in"]
    assert json.loads(route.calls.last.request.content)["urls"] == ["https://a.in"]
    assert await tinyfish.fetch(["file:///etc/passwd"]) == []
    assert route.call_count == 1
