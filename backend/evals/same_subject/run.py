"""The subject gate before a Correction: would-be contradictions labelled "same" (a real
contradiction) or "different" (the quote is real but about another plan, period, region…).

Run from backend/: `uv run python -m evals.same_subject.run`. Scores go to data/results.jsonl
(resumable: delete it after changing the wording or the model); the report to data/report.md.
The gate is the app's own `Gates.same_subject`, behind the same redaction as in production.
"""

import asyncio
import statistics
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel

from app.core.config import get_settings
from app.llm import Role
from app.llm.openrouter_decisions import OpenRouterDecisions
from app.verifier import Gates, MaterialCitation
from evals.recording import SWEEP, Recording, as_in_production, threshold_rows

DATA = Path(__file__).parent / "data"
CASES = DATA / "contradictions.jsonl"
RESULTS = DATA / "results.jsonl"
REPORT = DATA / "report.md"
CONCURRENCY = 6


class Case(BaseModel):
    id: str
    language: str
    said_by: str
    claim: str
    filename: str
    location: str
    passage: str
    quote: str
    label: Literal["same", "different"]
    category: str
    hard: bool
    note: str


class Result(BaseModel):
    id: str
    model: str
    p: float | None
    latency_ms: float


def load[T: BaseModel](path: Path, kind: type[T]) -> list[T]:
    return [kind.model_validate_json(line) for line in path.read_text().splitlines() if line]


def load_results(model: str) -> dict[str, Result]:
    if not RESULTS.exists():
        return {}
    return {r.id: r for r in load(RESULTS, Result) if r.model == model}


async def score(model_id: str) -> None:
    settings = get_settings()
    done = load_results(model_id)
    cases = [c for c in load(CASES, Case) if c.id not in done]
    gate = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient() as http:
        inner = OpenRouterDecisions.from_settings(http, settings, model_id)

        async def judged(case: Case) -> None:
            recording = Recording(inner)
            redacted = as_in_production(recording, settings, Role.SUBJECT_GATE, http)
            gates = Gates(redacted, 0.0, redacted, 1.0, redacted, 0.0)
            citation = MaterialCitation(
                None, case.filename, case.location, case.passage, case.quote
            )
            async with gate:
                await gates.same_subject(case.claim, citation)
            result = Result(
                id=case.id, model=model_id, p=recording.p, latency_ms=recording.latency_ms
            )
            with RESULTS.open("a") as out:
                out.write(result.model_dump_json() + "\n")

        await asyncio.gather(*(judged(case) for case in cases))
    print(f"{model_id}: {len(cases)} judged")


def report(model_id: str, threshold: float) -> str:
    results = load_results(model_id)
    cases = load(CASES, Case)
    scored = [(c, r.p) for c in cases if (r := results.get(c.id)) is not None and r.p is not None]
    same = [p for c, p in scored if c.label == "same"]
    different = [p for c, p in scored if c.label == "different"]
    rows = threshold_rows(same, different, SWEEP)
    table = [
        f"| Threshold | False Corrections let through (of {len(different)}) "
        f"| Real Corrections lost (of {len(same)}) |",
        "|---|---|---|",
        *(f"| {t:.2f} | {fa} | {m} |" for t, fa, m in rows),
    ]
    zero = max(different) + 1e-6 if different else 0.0
    kept = sum(p >= zero for p in same)
    wrong = [
        f"- `{c.id}` {'let through' if c.label == 'different' else 'lost'}, p={p:.3f}, "
        f"{c.language}, {c.category}{' (hard)' if c.hard else ''}: {c.note}"
        for c, p in sorted(scored, key=lambda cp: cp[1])
        if (p >= threshold) != (c.label == "same")
    ]
    latencies = [r.latency_ms for r in results.values() if r.p is not None]
    p95 = statistics.quantiles(latencies, n=20)[18]
    return f"""# Subject gate on {model_id}

{len(cases)} would-be Corrections; {len(cases) - len(scored)} not judged.
Latency median / p95: {statistics.median(latencies):.0f} / {p95:.0f} ms.
Highest "different" probability: {max(different):.3f}; at a threshold just above it, {kept} of
{len(same)} real Corrections are kept. Lowest "same": {min(same):.3f}.

{chr(10).join(table)}

Wrong at {threshold}:

{chr(10).join(wrong) or "none"}
"""


def main() -> None:
    settings = get_settings()
    model_id = settings.subject_decision_model
    asyncio.run(score(model_id))
    text = report(model_id, settings.subject_threshold)
    REPORT.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
