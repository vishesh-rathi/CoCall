"""Whether a sentence opening with the Agent's name speaks to it, on labelled sentences as Saaras
writes them (no comma, no question mark): the judge's probability for each, then a threshold sweep.

Run from backend/: `uv run python -m evals.addressing.run`; the report goes to data/report.md.
The judge is the app's own `AddressJudge`, behind the same redaction as in production.
"""

import asyncio
import statistics
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel

from app.core.config import get_settings
from app.llm import ModelError, Role
from app.llm.openrouter_decisions import OpenRouterDecisions
from app.voice.addressing import AddressJudge, AddressLimits
from evals.recording import SWEEP, Recording, as_in_production, threshold_rows

DATA = Path(__file__).parent / "data"
CONCURRENCY = 6


class Sentence(BaseModel):
    id: str
    language: str
    text: str
    label: Literal["to_agent", "about"]


async def main() -> None:
    settings = get_settings()
    lines = (DATA / "sentences.jsonl").read_text().splitlines()
    sentences = [Sentence.model_validate_json(line) for line in lines]
    gate = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient() as http:
        inner = OpenRouterDecisions.from_settings(http, settings, settings.address_decision_model)

        async def judged(sentence: Sentence) -> tuple[Sentence, float, float] | None:
            recording = Recording(inner)
            judge = AddressJudge(as_in_production(recording, settings, Role.ADDRESS_GATE, http))
            async with gate:
                try:
                    p = await judge.probability(sentence.text)
                except ModelError as error:
                    print(f"{sentence.id}: {error}")
                    return None
            return sentence, p, recording.latency_ms

        results = [r for r in await asyncio.gather(*map(judged, sentences)) if r is not None]

    to_agent = [p for s, p, _ in results if s.label == "to_agent"]
    about = [p for s, p, _ in results if s.label == "about"]
    threshold = AddressLimits().threshold
    report = [
        f"# Addressing: {settings.address_decision_model}",
        "",
        f"{len(results)} of {len(sentences)} judged; median "
        f"{statistics.median(ms for _, _, ms in results):.0f} ms.",
        "",
        f"| Threshold | Mentions answered (of {len(about)}) | Calls missed (of {len(to_agent)}) |",
        "|---|---|---|",
        *(f"| {t:.2f} | {fa} | {m} |" for t, fa, m in threshold_rows(to_agent, about, SWEEP)),
        "",
        f"## Wrong at {threshold}",
        "",
        *(
            f"- {p:.2f} {s.label} ({s.language}): {s.text}"
            for s, p, _ in results
            if (p >= threshold) != (s.label == "to_agent")
        ),
    ]
    (DATA / "report.md").write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    asyncio.run(main())
