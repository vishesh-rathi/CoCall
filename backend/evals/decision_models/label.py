"""Label every Utterance with both labeller models, independently (ticket 25).

Run from backend/: `uv run python -m evals.decision_models.label`. Resumes where it stopped:
Utterances already in a labeller's file are skipped.
"""

import asyncio
from collections.abc import Sequence

from pydantic import BaseModel

from app.core.config import get_settings
from app.llm import ModelError
from app.llm.openai_compatible import OpenAICompatibleModel
from evals.decision_models.common import (
    LABELLERS,
    LABELS,
    ClaimKind,
    ClaimLabel,
    LabelledUtterance,
    Meeting,
    ModelLabel,
    context_of,
    labels_path,
    load_meetings,
    load_model_labels,
    load_utterances,
)

CONCURRENCY = 8

CALL_1_SYSTEM = """You label test data for a meeting assistant that fact-checks Indian B2B
sales calls.

Question: does the TURN TO CHECK contain at least one Claim?

A Claim is a statement the speaker presents as fact: about the seller's offering (prices, features,
terms), the deal, the companies or people on the call, or the wider world (economy, regulation,
companies, statistics). It does not need to be true or important, only presented as fact.

NOT Claims: opinions and impressions, plans, promises and offers ("we'll give you 20% off"),
proposals, questions (even ones containing figures), hypotheticals, greetings, small talk, filler,
and statements about what someone wants or feels.

Examples:
- "Our enterprise plan is ₹2,000 per seat per month." -> yes
- "RBI ने repo rate 6.5% पे hold किया है।" -> yes
- "Is the repo rate still 6.5%?" -> no (question)
- "We'll throw in onboarding for free if you sign this quarter." -> no (promise)
- "Honestly, I think your current vendor is overpriced." -> no (opinion)
- "हाँ हाँ, बिल्कुल, ठीक है।" -> no (filler)
- "Last year we had 40% churn on the old tool." -> yes

The turn may be in English or Hinglish (Devanagari with English words in Latin script). Earlier
turns are context only. Give a one-line reason."""

CALL_2_SYSTEM = """You label test data for a meeting assistant that fact-checks Indian B2B
sales calls.

A Claim from the call is given as a self-contained English sentence, with the meeting's parties.
Decide which kind it is. Privacy comes first: a Claim may be sent to a public web search only if it
is public_checkable, so when a Claim reveals anything about the parties, it is confidential.

- confidential: about the parties to this call: the seller, the client, their people, their
  products' prices and terms, their plans, numbers, customers, partners, or this deal. This holds
  even when the party, or the customer named, is a famous public company ("Infosys is about to
  sign with us" is confidential: it reveals the seller's pipeline).
- public_checkable: about the wider world, checkable on reputable public sources (regulators,
  statistics offices, company filings, established references), and revealing nothing about the
  parties. A public company that is not a party, named as general context, is public_checkable
  ("Infosys reported FY24 revenue of $18.6 billion").
- not_checkable: presented as fact but neither about the parties nor verifiable publicly: vague
  generalities ("most CFOs hate spreadsheets"), unattributed anecdotes about third parties,
  unfalsifiable statements.

Give a one-line reason."""


class _Call1(BaseModel):
    reason: str
    contains_claim: bool


class _Call2(BaseModel):
    reason: str
    label: ClaimKind


async def label_call_1(
    model: OpenAICompatibleModel, utterance: LabelledUtterance, context: Sequence[LabelledUtterance]
) -> _Call1:
    earlier = "\n".join(u.line() for u in context) or "(none)"
    return await model.answer(
        task="label-claims",
        system=CALL_1_SYSTEM,
        prompt=(
            f"<earlier_turns>\n{earlier}\n</earlier_turns>\n\n"
            f"<turn_to_check>\n{utterance.line()}\n</turn_to_check>"
        ),
        schema=_Call1,
        max_output_tokens=800,
    )


async def label_call_2(
    model: OpenAICompatibleModel, meeting: Meeting, utterance: LabelledUtterance, claim: str
) -> ClaimLabel:
    answer = await model.answer(
        task="label-claim-kind",
        system=CALL_2_SYSTEM,
        prompt=(
            f"<meeting>{meeting.describe()}</meeting>\n"
            f"<said>{utterance.line()}</said>\n"
            f"<claim>{claim}</claim>"
        ),
        schema=_Call2,
        max_output_tokens=800,
    )
    return ClaimLabel(label=answer.label, reason=answer.reason)


async def label_one(
    model: OpenAICompatibleModel,
    meeting: Meeting,
    utterance: LabelledUtterance,
    context: Sequence[LabelledUtterance],
) -> ModelLabel:
    call_1 = await label_call_1(model, utterance, context)
    claims = [await label_call_2(model, meeting, utterance, c.text) for c in utterance.claims]
    return ModelLabel(
        id=utterance.id,
        contains_claim=call_1.contains_claim,
        reason=call_1.reason,
        claims=claims,
    )


async def label_all(model_id: str) -> None:
    utterances = load_utterances()
    meetings = load_meetings()
    done = load_model_labels(model_id)
    todo = [u for u in utterances if u.id not in done]
    model = OpenAICompatibleModel.from_settings(get_settings(), model_id=model_id)
    gate = asyncio.Semaphore(CONCURRENCY)
    path = labels_path(model_id)
    failures: list[str] = []

    async def run(utterance: LabelledUtterance) -> None:
        async with gate:
            try:
                label = await label_one(
                    model,
                    meetings[utterance.meeting],
                    utterance,
                    context_of(utterance, utterances),
                )
            except ModelError as error:
                failures.append(f"{utterance.id}: {error}")
                return
        with path.open("a") as out:
            out.write(label.model_dump_json() + "\n")

    await asyncio.gather(*(run(u) for u in todo))
    print(f"{model_id}: {len(todo) - len(failures)} labelled, {len(failures)} failed")
    for failure in failures:
        print(f"  {failure}")


async def main() -> None:
    LABELS.mkdir(parents=True, exist_ok=True)
    await asyncio.gather(*(label_all(model_id) for model_id in LABELLERS))


if __name__ == "__main__":
    asyncio.run(main())
