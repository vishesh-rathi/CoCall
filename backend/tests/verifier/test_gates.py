"""The decision-model gates on their own; how the Verifier uses them is in `test_verifier`."""

import pytest

from app.verifier import Gates, MaterialCitation
from tests.verifier.fakes import FixedDecisions

PRO_ON_PAGE_4 = MaterialCitation(
    None,
    "pricing.pdf",
    "page 4",
    "Basic plan: up to 10 users. Pro plan: up to 50 users.",
    "Basic plan: up to 10 users",
)


def gates(subject: FixedDecisions) -> Gates:
    return Gates(FixedDecisions(), 0.2, FixedDecisions(), 0.9, subject, 0.6)


@pytest.mark.parametrize(("p", "same"), [(0.6, True), (0.59, False)])
async def test_a_quote_is_about_the_claims_subject_only_at_the_threshold_or_above(
    p: float, same: bool
) -> None:
    assert await gates(FixedDecisions(p=p)).same_subject("Pro has 10 users.", PRO_ON_PAGE_4) is same


async def test_a_failed_subject_check_keeps_the_correction_back() -> None:
    subject = FixedDecisions(failing=True)

    assert not await gates(subject).same_subject("Pro has 10 users.", PRO_ON_PAGE_4)


async def test_the_subject_check_reads_the_claim_the_whole_passage_its_place_and_the_quote() -> (
    None
):
    subject = FixedDecisions()

    await gates(subject).same_subject("Pro has 10 users.", PRO_ON_PAGE_4)

    [state] = subject.states
    assert "Pro has 10 users." in state
    assert "pricing.pdf, page 4" in state
    assert "Pro plan: up to 50 users." in state
    assert state.endswith("Basic plan: up to 10 users")
