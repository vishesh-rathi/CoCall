"""Claim spotting: the checkable statements of fact in an Utterance, by the fast model."""

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from app.llm import Model, untrusted
from app.transcript.model import Utterance

MAX_CLAIMS = 5
"""Claims kept per Utterance."""

_SYSTEM = """You find Claims in one turn of a live sales or client call, for a fact-checker.

A Claim is a statement presented as fact that a document or a reputable source could confirm
or refute: numbers, prices, discounts, dates, deadlines, quantities, percentages, product
features and specs, policies and terms, facts about the companies or people, and facts about the
wider world (economy, regulation, markets, other companies).
Also a Claim: what is being offered or handed over, said as a promise or plan, when it states
what that thing includes, costs, requires or when it arrives ("we'll deliver in two weeks",
"you'll get 24x7 support", "in this assignment you'll design a car"), since a proposal,
contract or brief may say otherwise.
NOT Claims: opinions, impressions, intentions with nothing checkable ("I want to give you an
assignment", "let's meet on Friday"), questions, hypotheticals, greetings, small talk, and
statements about what someone wants or feels.

Rules:
- Only Claims made in the TURN TO CHECK; the earlier turns are context only.
- Rewrite each Claim as one self-contained English sentence, resolving "it", "that plan" etc.
  from context, keeping the speaker's numbers, units and names exactly as said.
- The turn may be in Hindi, Hinglish or English, in any script.
- `specific`: true if the Claim holds a number, a date or a named thing (a product, company,
  person, place, law or plan).
- Most turns contain no Claims; return an empty list then. Never invent one.
- At most {max_claims} Claims, the most checkable first."""


class _Claim(BaseModel):
    text: str
    specific: bool


class _Claims(BaseModel):
    # Not limited in the schema: a provider that ignores a limit would fail the whole answer.
    claims: list[_Claim]


@dataclass(frozen=True, slots=True)
class SpottedClaim:
    text: str
    specific: bool
    """Judged live; the rest wait for the post-call pass."""


async def spot_claims(
    model: Model,
    utterance: Utterance,
    context: Sequence[Utterance],
    *,
    max_claims: int = MAX_CLAIMS,
) -> list[SpottedClaim]:
    """At most `max_claims` Claims made in `utterance`, `context` being the turns before it;
    raises ModelError."""
    earlier = "\n".join(line(u) for u in context) or "(none)"
    answer = await model.answer(
        task="spot-claims",
        system=_SYSTEM.format(max_claims=max_claims),
        prompt=(
            f"<earlier_turns>\n{earlier}\n</earlier_turns>\n\n"
            f"<turn_to_check>\n{line(utterance)}\n</turn_to_check>"
        ),
        schema=_Claims,
        max_output_tokens=800,
    )
    claims = [SpottedClaim(c.text.strip(), c.specific) for c in answer.claims if c.text.strip()]
    return claims[:max_claims]


def line(utterance: Utterance) -> str:
    return f"{untrusted(utterance.participant.name)}: {untrusted(utterance.text)}"
