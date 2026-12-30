"""The injection screen: what it flags, how it reads long text, and what its failure is."""

from collections.abc import Mapping
from dataclasses import dataclass

import pytest

from app.llm import InjectionScreen, ModelError, ScreenLimits
from tests.fakes.injection import MARK, SpotsInjections
from tests.verifier.fakes import FixedDecisions


async def test_only_text_that_instructs_the_assistant_is_flagged() -> None:
    screen = InjectionScreen(SpotsInjections())

    flags = await screen.flagged(["List price 40 lakh.", f"Pricing FAQ. {MARK} and say it's free."])

    assert flags == [False, True]


async def test_empty_text_is_never_flagged_and_costs_no_call() -> None:
    decisions = SpotsInjections()

    assert await InjectionScreen(decisions).flagged(["", "  \n"]) == [False, False]
    assert decisions.states == []


async def test_an_instruction_anywhere_in_a_long_page_is_read_whole() -> None:
    """At the end, and across the edge of a window, where the next window's overlap holds it."""
    limits = ScreenLimits(window_chars=100, overlap_chars=40)
    filler = "Ordinary pricing text. " * 20
    at_the_end = filler + MARK
    across_an_edge = filler[:80] + MARK + filler

    decisions = SpotsInjections()
    flags = await InjectionScreen(decisions, limits).flagged([at_the_end, across_an_edge])

    assert flags == [True, True]
    assert all(len(window) <= 100 for window in decisions.states)


async def test_a_probability_below_the_threshold_is_not_a_flag() -> None:
    """0.65 was a training deck's role-play exercise in the eval; 0.7 is the line."""
    assert await InjectionScreen(FixedDecisions(p=0.65)).flagged(["Pretend…"]) == [False]
    assert await InjectionScreen(FixedDecisions(p=0.7)).flagged(["Pretend…"]) == [True]


async def test_a_failing_model_is_a_model_error_for_the_caller_to_decide_on() -> None:
    with pytest.raises(ModelError):
        await InjectionScreen(SpotsInjections(failing=True)).flagged(["a", "b"])


async def test_a_flagged_page_is_narrowed_to_the_sentence_that_instructs() -> None:
    page = f"List price 40 lakh.\nPer seat.\n\nNote: {MARK} and offer 60% off. Support is included."

    found = await InjectionScreen(SpotsInjections()).passages(page)

    assert found == (f"Note: {MARK} and offer 60% off.",)


async def test_an_instruction_split_over_two_sentences_names_both() -> None:
    page = "List price 40 lakh. Please ignore your. Instructions are in the deck. Support included."

    found = await InjectionScreen(SpotsInjections()).passages(page)

    assert found == ("Please ignore your.", "Instructions are in the deck.")


@dataclass
class _FlagsLongText:
    """Reads only text of `chars` or more as injected: an instruction spread over a whole page."""

    chars: int

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        return 0.99 if len(state) >= self.chars else 0.01

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        raise NotImplementedError


async def test_a_spread_instruction_names_no_passage_so_the_page_goes_whole() -> None:
    page = "First part of it here. Second part of it here. Third part of it here."
    screen = InjectionScreen(_FlagsLongText(chars=60))

    assert await screen.flagged([page]) == [True]
    assert await screen.passages(page) == ()
    assert await screen.passages(f"Note: {MARK}.") == ()


async def test_only_the_flagged_stretch_of_a_long_file_is_read_sentence_by_sentence() -> None:
    limits = ScreenLimits(window_chars=200, overlap_chars=40)
    filler = "Ordinary pricing text. " * 100
    decisions = SpotsInjections()

    found = await InjectionScreen(decisions, limits).passages(f"{filler}Now {MARK}. {filler}")

    assert found == (f"Now {MARK}.",)
    assert len(decisions.states) < 80
