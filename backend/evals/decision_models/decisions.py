"""One client for the candidate decision models, all through OpenRouter's decisions endpoint.

Sarvam Prism (`/v2/systemone`) was also measured and dropped; its numbers are in ticket 25."""

import asyncio
import time
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import BaseModel

OPENROUTER_DECISIONS = "https://openrouter.ai/api/alpha/decisions"
TIMEOUT_S = 60.0
RETRIES = 4
RETRYABLE = {429, 500, 502, 503, 524, 529}


@dataclass(frozen=True)
class Candidate:
    model: str
    usd_per_million_input: float

    @property
    def slug(self) -> str:
        return self.model.replace("/", "__")


INR_PER_USD = 85.0
CANDIDATES = (
    Candidate("liquid/d1.3-ultra", 0.042),
    Candidate("google/gemini-decision-1", 0.10),
    Candidate("google/gemini-decision-2", 0.10),
)


class Noul(BaseModel):
    type: Literal["noul"]
    noul: float


class Choice(BaseModel):
    type: Literal["choice"]
    choice: str
    probabilities: dict[str, float]


class Refusal(BaseModel):
    type: Literal["refusal"]


class Usage(BaseModel):
    input_tokens: int


class DecisionResponse(BaseModel):
    answers: dict[str, Noul | Choice | Refusal]
    usage: Usage


class DecisionError(RuntimeError):
    pass


@dataclass(frozen=True)
class Decision:
    answers: dict[str, Noul | Choice | Refusal]
    input_tokens: int
    latency_ms: float


class DecisionClient:
    def __init__(self, http: httpx.AsyncClient, openrouter_key: str) -> None:
        self._http = http
        self._key = openrouter_key

    async def decide(
        self, candidate: Candidate, state: str, questions: dict[str, object]
    ) -> Decision:
        if not self._key:
            raise DecisionError("No OpenRouter API key")
        headers = {"Authorization": f"Bearer {self._key}"}
        body = {"model": candidate.model, "state": state, "questions": questions}
        for attempt in range(RETRIES):
            started = time.perf_counter()
            response = await self._http.post(
                OPENROUTER_DECISIONS, json=body, headers=headers, timeout=TIMEOUT_S
            )
            latency_ms = (time.perf_counter() - started) * 1000
            if response.status_code == 200:
                parsed = DecisionResponse.model_validate_json(response.content)
                return Decision(parsed.answers, parsed.usage.input_tokens, latency_ms)
            if response.status_code not in RETRYABLE or attempt == RETRIES - 1:
                raise DecisionError(f"{candidate.model}: {response.status_code} {response.text}")
            await asyncio.sleep(min(float(response.headers.get("retry-after", 2**attempt)), 30.0))
        raise DecisionError(f"{candidate.model}: no answer")
