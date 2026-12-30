from typing import Any
from uuid import uuid4

import pytest

from app.materials import Passage
from app.verifier import Finding, MaterialCitation, Outcome, Source
from app.verifier.evidence import figures_backed, quote_found, widened
from app.verifier.judging import judge
from tests.llm.scripted_model import Request, ScriptedModel


class SameSubject:
    """The same-subject gate's stand-in: answers `same`, recording what it was asked about."""

    def __init__(self, same: bool = True) -> None:
        self.same = same
        self.asked: list[tuple[str, MaterialCitation]] = []

    async def __call__(self, claim: str, citation: MaterialCitation) -> bool:
        self.asked.append((claim, citation))
        return self.same


PAGE_300 = Passage(
    uuid4(), "pricing.pdf", "page 300", "Enterprise plan:  ₹40 lakh per year,\nup to 500 seats."
)
OTHER = Passage(uuid4(), "faq.pdf", "page 2", "Support is 24x7.")


def judged(**answer: Any) -> ScriptedModel:
    defaults: dict[str, Any] = {
        "outcome": "unverifiable",
        "confidence": "high",
        "passage": None,
        "quote": None,
        "correction": None,
    }

    def script(_request: Request) -> dict[str, Any]:
        return defaults | answer

    return ScriptedModel(script)


async def judged_claim(
    model: ScriptedModel,
    claim: str = "Enterprise is 30 lakh a year.",
    same_subject: SameSubject | None = None,
) -> Finding:
    return await judge(
        model, claim, "Ravi", [OTHER, PAGE_300], same_subject=same_subject or SameSubject()
    )


CONTRADICTION: dict[str, Any] = {
    "outcome": "contradicted",
    "passage": "P2",
    "quote": "Enterprise plan: ₹40 lakh per year",
    "correction": "Enterprise is ₹40 lakh per year (page 300).",
}


async def test_a_confident_contradiction_quoted_from_a_retrieved_passage_is_a_correction() -> None:
    model = judged(
        outcome="contradicted",
        passage="P2",
        quote="Enterprise plan: ₹40 lakh per year",
        correction="Enterprise is ₹40 lakh per year (page 300).",
    )

    finding = await judged_claim(model)

    assert finding == Finding(
        Source.MATERIALS,
        Outcome.CONTRADICTED,
        MaterialCitation(
            PAGE_300.material_id,
            "pricing.pdf",
            "page 300",
            PAGE_300.text,
            "Enterprise plan: ₹40 lakh per year",
        ),
        "Enterprise is ₹40 lakh per year (page 300).",
    )


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"confidence": "low"}, id="low confidence"),
        pytest.param({"correction": None}, id="no correction"),
        pytest.param({"quote": "Enterprise plan: ₹30 lakh per year"}, id="quote not in passage"),
        pytest.param({"passage": "P1"}, id="quote not in the passage cited"),
        pytest.param({"passage": "P7"}, id="passage never retrieved"),
    ],
)
async def test_a_contradiction_without_solid_evidence_is_never_a_correction(
    answer: dict[str, Any],
) -> None:
    contradiction = {
        "outcome": "contradicted",
        "passage": "P2",
        "quote": "₹40 lakh per year",
        "correction": "It is ₹40 lakh.",
    }

    finding = await judged_claim(judged(**(contradiction | answer)))

    assert finding == Finding(Source.MATERIALS, Outcome.UNVERIFIABLE)


async def test_a_contradiction_quoted_from_a_passage_about_something_else_is_no_correction() -> (
    None
):
    same_subject = SameSubject(same=False)

    finding = await judged_claim(judged(**CONTRADICTION), same_subject=same_subject)

    assert finding == Finding(Source.MATERIALS, Outcome.UNVERIFIABLE)
    [(claim, citation)] = same_subject.asked
    assert claim == "Enterprise is 30 lakh a year."
    assert citation.location == "page 300"
    assert citation.quote == "Enterprise plan: ₹40 lakh per year"


async def test_only_a_would_be_correction_is_checked_for_its_subject() -> None:
    same_subject = SameSubject(same=False)
    supported = judged(outcome="supported", passage="P2", quote="up to 500 seats")
    unsolid = judged(**(CONTRADICTION | {"quote": "Enterprise plan: ₹30 lakh per year"}))

    assert (await judged_claim(supported, same_subject=same_subject)).outcome is Outcome.SUPPORTED
    assert (await judged_claim(unsolid, same_subject=same_subject)).outcome is Outcome.UNVERIFIABLE
    assert same_subject.asked == []


async def test_supported_needs_a_real_quote_too() -> None:
    real = await judged_claim(judged(outcome="supported", passage="P2", quote="up to 500 seats"))
    made_up = await judged_claim(judged(outcome="supported", passage="P2", quote="up to 900 seats"))

    assert real.outcome is Outcome.SUPPORTED
    assert made_up.outcome is Outcome.UNVERIFIABLE


async def test_no_passages_means_unverifiable_without_asking_the_model() -> None:
    model = judged(outcome="supported")

    finding = await judge(model, "Enterprise is 40 lakh.", "Ravi", [], same_subject=SameSubject())

    assert finding.outcome is Outcome.UNVERIFIABLE
    assert model.requests == []


async def test_the_judge_reads_only_the_retrieved_passages_with_their_places() -> None:
    model = judged()

    await judged_claim(model)

    [request] = model.requests
    assert '<passage id="P2" material="pricing.pdf" location="page 300">' in request.prompt
    assert "conservative" in request.system


def test_a_quote_matches_despite_spacing_line_breaks_and_case() -> None:
    assert quote_found("enterprise PLAN: ₹40 lakh per year, up to", PAGE_300.text, min_chars=8)


def test_a_quote_matches_despite_typographic_quotes_dashes_and_hyphenation() -> None:
    page = 'The "Pro" plan - 24x7 support, renew-\nable yearly.'
    quote = "the \u201cpro\u201d plan \u2014 24x7 support, renewable"

    assert quote_found(quote, page, min_chars=8)


@pytest.mark.parametrize(
    ("quote", "found"), [("₹40 lak", False), ("₹40 lakh", True), ("  ", False)]
)
def test_a_quote_needs_a_minimum_length_to_count(quote: str, found: bool) -> None:
    assert quote_found(quote, PAGE_300.text, min_chars=8) is found


@pytest.mark.parametrize(
    ("statement", "evidence", "backed"),
    [
        ("Enterprise is ₹40 lakh", "Enterprise: ₹40,00,000 a year", True),
        ("Enterprise is ₹40 lakh", "Price (₹ lakh) | Enterprise | 40", True),
        ("Between 40 and 50 lakh", "from ₹40 lakh to ₹50 lakh", True),
        ("Enterprise is ₹40 crore", "Enterprise is ₹40 lakh", False),
        ("Enterprise is ₹45 lakh", "Enterprise is ₹40 lakh", False),
        ("The sheet says ₹1.2 crore", "a deal of 1 crore 20 lakh", True),
        ("The sheet says ₹1 crore 20 lakh", "a deal of ₹1.2 crore", True),
        ("The sheet says ₹1.3 crore", "a deal of 1 crore 20 lakh", False),
        ("The term is 30 days", "The term is thirty days", True),
        ("The term is 60 days", "The term is thirty days", False),
        ("It is ₹1 crore", "No one said so", False),
    ],
)
def test_a_figure_is_backed_only_at_the_scale_the_evidence_states(
    statement: str, evidence: str, backed: bool
) -> None:
    assert figures_backed(statement, evidence) is backed


RATES = "Term: 30 days\nPro is ₹4,999 a month. Teams is ₹9,999.\nRefunds take 30 working days."


@pytest.mark.parametrize(
    ("quote", "whole"),
    [
        ("₹4,999", "Pro is ₹4,999 a month."),
        ("30 days", "Term: 30 days"),
        ("₹4,99", "₹4,99"),  # part of a figure
        ("30", "30"),  # in two places
        ("₹5,999", "₹5,999"),  # nowhere
        ("Teams is ₹9,999", "Teams is ₹9,999"),  # long enough as it is
    ],
)
def test_a_short_quote_found_in_one_place_is_widened_to_its_sentence(
    quote: str, whole: str
) -> None:
    assert widened(quote, RATES, min_chars=8) == whole


async def test_a_short_quote_only_one_place_holds_still_makes_a_correction() -> None:
    passage = Passage(uuid4(), "terms.pdf", "page 2", "Notice: thirty days.\nPro 499, Teams 40.")
    model = judged(
        outcome="contradicted", passage="P1", quote="thirty", correction="Notice is 30 days."
    )

    finding = await judge(
        model, "Notice is 60 days.", "Ravi", [passage], same_subject=SameSubject()
    )

    assert finding.outcome is Outcome.CONTRADICTED
    assert isinstance(finding.citation, MaterialCitation)
    assert finding.citation.quote == "Notice: thirty days."


async def test_a_widened_quote_backs_no_figure_the_judge_didnt_quote() -> None:
    passage = Passage(uuid4(), "terms.pdf", "page 2", "Pro 499, Teams 40.")
    model = judged(outcome="contradicted", passage="P1", quote="499", correction="Pro is 40.")

    finding = await judge(model, "Pro is 60.", "Ravi", [passage], same_subject=SameSubject())

    assert finding.outcome is Outcome.UNVERIFIABLE


@pytest.mark.parametrize(
    ("quote", "page"),
    [
        ("5,00,000 per user", "Price is 15,00,000 per user."),
        ("Price is 5,00", "Price is 5,000 a seat."),
        ("Rate is 6.2", "Rate is 6.25 per cent."),
        ("25 per cent", "Rate is 6.25 per cent."),
    ],
)
def test_a_quote_cut_in_the_middle_of_a_number_is_not_found(quote: str, page: str) -> None:
    assert not quote_found(quote, page, min_chars=8)


def test_a_quote_ending_at_a_number_before_punctuation_is_found() -> None:
    assert quote_found("Price is 5,000", "Price is 5,000. Billed yearly.", min_chars=8)
