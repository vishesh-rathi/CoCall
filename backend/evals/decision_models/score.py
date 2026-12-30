"""Ask each candidate decision model both gate questions for the whole labelled set (ticket 25).

Run from backend/: `uv run python -m evals.decision_models.score`. Raw probabilities, latency and
tokens go to data/results/<model>.jsonl; `report` turns them into the table. Resumes per model.
"""

import asyncio
from collections.abc import Sequence
from pathlib import Path

import httpx
from pydantic import BaseModel

from app.core.config import get_settings
from evals.decision_models.common import (
    CLAIM_KINDS,
    RESULTS,
    ClaimKind,
    LabelledUtterance,
    Meeting,
    context_of,
    load_meetings,
    load_utterances,
)
from evals.decision_models.decisions import (
    CANDIDATES,
    Candidate,
    Choice,
    DecisionClient,
    DecisionError,
    Noul,
)

CONCURRENCY = 6

# The same wording the Verifier's gates will use (ADR 0011), for every candidate.
CALL_1 = {
    "contains_claim": {
        "type": "noul",
        "instructions": (
            "This is one turn of an Indian B2B sales call, in English or Hinglish, with earlier "
            "turns for context. Does the LAST turn contain a Claim: a statement presented as fact "
            "about the seller's offering, the deal, the companies or people on the call, or the "
            "wider world? Opinions, plans, promises, offers, questions, hypotheticals, greetings, "
            "small talk and filler are not Claims."
        ),
        "criteria": {
            "true": "The last turn presents at least one thing as fact.",
            "false": "The last turn is only opinion, plan, promise, question, greeting or filler.",
        },
    }
}

CALL_2 = {
    "kind": {
        "type": "choice",
        "instructions": (
            "A Claim made on a sales call, with the meeting's parties. Decide whether it is safe "
            "and useful to check on the public web. Privacy first: anything that reveals "
            "something about the parties is confidential, even when a party or a customer named "
            "is a famous public company."
        ),
        "criteria": {
            "confidential": (
                "About the parties to this call: the seller, the client, their people, prices, "
                "terms, plans, numbers, customers, partners, or this deal."
            ),
            "public_checkable": (
                "About the wider world, checkable on reputable public sources, and revealing "
                "nothing about the parties."
            ),
            "not_checkable": (
                "Presented as fact but neither about the parties nor verifiable publicly."
            ),
        },
    }
}


class ClaimResult(BaseModel):
    probabilities: dict[ClaimKind, float] | None
    latency_ms: float
    input_tokens: int


class UtteranceResult(BaseModel):
    id: str
    p_claim: float | None
    """None when the model refused."""
    latency_ms: float
    input_tokens: int
    claims: list[ClaimResult]


def call_1_state(utterance: LabelledUtterance, context: Sequence[LabelledUtterance]) -> str:
    earlier = "\n".join(u.line() for u in context)
    return f"Earlier turns:\n{earlier or '(none)'}\n\nLast turn:\n{utterance.line()}"


def call_2_state(meeting: Meeting, utterance: LabelledUtterance, claim: str) -> str:
    return f"Meeting: {meeting.describe()}\nSaid: {utterance.line()}\nClaim: {claim}"


async def score_one(
    client: DecisionClient,
    candidate: Candidate,
    meeting: Meeting,
    utterance: LabelledUtterance,
    context: Sequence[LabelledUtterance],
) -> UtteranceResult:
    first = await client.decide(candidate, call_1_state(utterance, context), dict(CALL_1))
    answer = first.answers.get("contains_claim")
    claims: list[ClaimResult] = []
    for claim in utterance.claims:
        second = await client.decide(
            candidate, call_2_state(meeting, utterance, claim.text), dict(CALL_2)
        )
        kind = second.answers.get("kind")
        probabilities: dict[ClaimKind, float] | None = (
            {k: kind.probabilities.get(k, 0.0) for k in CLAIM_KINDS}
            if isinstance(kind, Choice)
            else None
        )
        claims.append(
            ClaimResult(
                probabilities=probabilities,
                latency_ms=second.latency_ms,
                input_tokens=second.input_tokens,
            )
        )
    return UtteranceResult(
        id=utterance.id,
        p_claim=answer.noul if isinstance(answer, Noul) else None,
        latency_ms=first.latency_ms,
        input_tokens=first.input_tokens,
        claims=claims,
    )


def results_path(candidate: Candidate) -> Path:
    return RESULTS / f"{candidate.slug}.jsonl"


def done_ids(candidate: Candidate) -> set[str]:
    path = results_path(candidate)
    if not path.exists():
        return set()
    return {
        UtteranceResult.model_validate_json(line).id
        for line in path.read_text().splitlines()
        if line.strip()
    }


async def score_all(client: DecisionClient, candidate: Candidate) -> None:
    utterances = load_utterances()
    meetings = load_meetings()
    done = done_ids(candidate)
    todo = [u for u in utterances if u.id not in done]
    gate = asyncio.Semaphore(CONCURRENCY)
    failures: list[str] = []

    async def run(utterance: LabelledUtterance) -> None:
        async with gate:
            try:
                result = await score_one(
                    client,
                    candidate,
                    meetings[utterance.meeting],
                    utterance,
                    context_of(utterance, utterances),
                )
            except (DecisionError, httpx.HTTPError) as error:
                failures.append(f"{utterance.id}: {error}")
                return
        with results_path(candidate).open("a") as out:
            out.write(result.model_dump_json() + "\n")

    # The first request alone, so a wrong model id or a gated model fails once, not 300 times.
    if todo:
        await run(todo[0])
        if failures:
            print(f"{candidate.model}: stopped after the first request: {failures[0]}")
            return
    await asyncio.gather(*(run(u) for u in todo[1:]))
    print(f"{candidate.model}: {len(todo) - len(failures)} scored, {len(failures)} failed")
    for failure in failures[:10]:
        print(f"  {failure}")


async def main() -> None:
    settings = get_settings()
    RESULTS.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient() as http:
        client = DecisionClient(http, settings.openrouter_api_key.get_secret_value())
        await asyncio.gather(*(score_all(client, c) for c in CANDIDATES))


if __name__ == "__main__":
    asyncio.run(main())
