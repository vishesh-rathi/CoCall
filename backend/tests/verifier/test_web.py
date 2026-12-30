from typing import Any

import pytest

from app.core.web import Page, SearchResult
from app.verifier import Outcome, WebCitation
from app.verifier.model import combined
from app.verifier.web import is_private_safe, web_finding
from tests.fakes.web import FakeWeb
from tests.llm.scripted_model import Request, ScriptedModel
from tests.verifier.fakes import RBI, RBI_PAGE

CLAIM = "RBI's repo rate is 6.5%."


def querying(query: str) -> ScriptedModel:
    def script(_request: Request) -> dict[str, Any]:
        return {"query": query}

    return ScriptedModel(script)


def judging(**answer: Any) -> ScriptedModel:
    defaults: dict[str, Any] = {
        "outcome": "contradicted",
        "source": 1,
        "trusted": True,
        "trust_reason": "The regulator itself",
        "same_entity_measure_period": True,
        "quote": "kept the policy repo rate at 6.25 per cent",
        "figure_date": "5 Dec 2026",
        "confidence": "high",
        "correction": "RBI's repo rate is 6.25% (5 Dec 2026).",
    }

    def script(_request: Request) -> dict[str, Any]:
        return defaults | answer

    return ScriptedModel(script)


async def checked(
    model: ScriptedModel,
    web: FakeWeb | None = None,
    query: str = "RBI policy repo rate",
    names: tuple[str, ...] = ("Ravi Kumar",),
) -> Any:
    return await web_finding(
        model=model,
        fast_model=querying(query),
        web=web or FakeWeb([RBI], [RBI_PAGE]),
        claim=CLAIM,
        said_by="Ravi Kumar",
        names=names,
    )


@pytest.mark.parametrize(
    ("query", "safe"),
    [
        ("RBI policy repo rate December 2026", True),
        ("RBI repo rate 6.5", False),
        ("repo rate 6.5 percent", False),
        ("Ravi repo rate", False),
        ("kumar's view on repo rate", False),
        ("account 50100123456780 owner bank", False),
        ("repo rate AKIAIOSFODNN7EXAMPLE", False),
    ],
)
def test_a_query_never_carries_the_spoken_figure_or_a_name(query: str, safe: bool) -> None:
    assert is_private_safe(query, CLAIM, ["Ravi Kumar"]) is safe


def test_a_query_obeys_the_same_rules_as_an_answers_lookup() -> None:
    """ADR 0016: at most 14 words, and no proper noun of the Materials, such as a codename."""
    materials = ["Pricing for the Zephyr rollout with Halcyon Freight: 6.5% off list."]

    assert is_private_safe("RBI repo rate", CLAIM, (), materials)
    assert not is_private_safe("Zephyr rollout repo rate", CLAIM, (), materials)
    assert not is_private_safe("halcyon freight interest rate", CLAIM, (), materials)
    assert not is_private_safe(" ".join(["RBI repo rate"] * 5), CLAIM, ())


async def test_a_query_naming_a_materials_codename_is_never_sent() -> None:
    web = FakeWeb([RBI], [RBI_PAGE])

    finding = await web_finding(
        model=judging(),
        fast_model=querying("Zephyr rollout repo rate"),
        web=web,
        claim=CLAIM,
        said_by="Ravi Kumar",
        names=(),
        materials=["The Zephyr rollout starts in March."],
    )

    assert finding is not None and finding.outcome is Outcome.UNVERIFIABLE
    assert web.queries == []


async def test_an_unsafe_query_is_never_sent() -> None:
    web = FakeWeb([RBI], [RBI_PAGE])

    finding = await checked(judging(), web, query="Ravi Kumar repo rate 6.5")

    assert finding.outcome is Outcome.UNVERIFIABLE
    assert web.queries == []


async def test_a_dated_trusted_source_quoted_from_its_page_contradicts() -> None:
    finding = await checked(judging())

    assert finding.outcome is Outcome.CONTRADICTED
    assert finding.correction == "RBI's repo rate is 6.25% (5 Dec 2026)."
    assert finding.citation == WebCitation(
        url=RBI.url,
        domain="rbi.org.in",
        title="Monetary policy",
        quote="kept the policy repo rate at 6.25 per cent",
        published="5 Dec 2026",
        trust_reason="The regulator itself",
    )


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"quote": "repo rate at 6.25 per cent, said a blog"}, id="quote not on page"),
        pytest.param({"trusted": False}, id="untrusted"),
        pytest.param({"trust_reason": None}, id="no trust reason"),
        pytest.param({"same_entity_measure_period": False}, id="FY24 against FY25"),
        pytest.param({"source": 4}, id="no such page"),
        pytest.param({"confidence": "low"}, id="low confidence"),
        pytest.param({"correction": None}, id="no correction"),
    ],
)
async def test_anything_short_of_the_rules_is_unverifiable(answer: dict[str, Any]) -> None:
    assert (await checked(judging(**answer))).outcome is Outcome.UNVERIFIABLE


async def test_a_source_without_a_date_can_support_but_never_contradict() -> None:
    undated = FakeWeb([RBI], [Page(RBI.url, RBI_PAGE.text, None)])

    contradicted = await checked(judging(figure_date=None), undated)
    supported = await checked(judging(outcome="supported", figure_date=None), undated)

    assert contradicted.outcome is Outcome.UNVERIFIABLE
    assert supported.outcome is Outcome.SUPPORTED


async def test_excluded_sites_never_count() -> None:
    forum = SearchResult("Thread", "…", "https://www.reddit.com/r/india/1", "reddit.com", None)
    web = FakeWeb([forum], [Page(forum.url, RBI_PAGE.text, "2026-12-05")])

    assert (await checked(judging(), web)).outcome is Outcome.UNVERIFIABLE


async def test_a_web_limit_leaves_the_claim_unverifiable_for_good(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = judging()

    finding = await checked(model, FakeWeb(limited=True))

    assert finding is not None and finding.outcome is Outcome.UNVERIFIABLE
    assert model.requests == []
    assert "Web limit reached" in caplog.text


async def test_an_outage_leaves_the_web_check_to_be_tried_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = judging()

    finding = await checked(model, FakeWeb(down=True))

    assert finding is None
    assert model.requests == []
    assert "it will be tried again" in caplog.text


async def test_a_page_publication_date_alone_never_dates_a_contradicting_figure() -> None:
    dated_page_only = FakeWeb([RBI], [Page(RBI.url, RBI_PAGE.text, "2026-12-05")])

    finding = await checked(judging(figure_date=None), dated_page_only)

    assert finding.outcome is Outcome.UNVERIFIABLE


async def test_a_correction_stating_a_figure_the_page_doesnt_give_is_refused() -> None:
    invented = judging(correction="RBI's repo rate is 5.75% (5 Dec 2026).")

    assert (await checked(invented)).outcome is Outcome.UNVERIFIABLE


@pytest.mark.parametrize("query", ["RBI repo rate 6.50", "RBI repo rate 06.5 percent"])
def test_the_spoken_figure_is_kept_off_the_web_however_written(query: str) -> None:
    assert not is_private_safe(query, CLAIM, ())


@pytest.mark.parametrize(
    ("materials", "web", "verdict"),
    [
        (Outcome.SUPPORTED, Outcome.UNVERIFIABLE, Outcome.SUPPORTED),
        (Outcome.CONTRADICTED, None, Outcome.CONTRADICTED),
        (Outcome.UNVERIFIABLE, Outcome.CONTRADICTED, Outcome.CONTRADICTED),
        (Outcome.SUPPORTED, Outcome.SUPPORTED, Outcome.SUPPORTED),
        (Outcome.CONTRADICTED, Outcome.CONTRADICTED, Outcome.CONTRADICTED),
        (Outcome.SUPPORTED, Outcome.CONTRADICTED, Outcome.CONFLICTING),
        (Outcome.CONTRADICTED, Outcome.SUPPORTED, Outcome.CONFLICTING),
        (Outcome.UNVERIFIABLE, Outcome.UNVERIFIABLE, Outcome.UNVERIFIABLE),
    ],
)
def test_findings_combine_into_the_verdict(
    materials: Outcome, web: Outcome | None, verdict: Outcome
) -> None:
    assert combined(materials, web) is verdict
