"""Moderation (security review F5) on a labelled set of questions and chat answers in English and
Indian languages: the judge's probability for each, then a threshold sweep.

Run from backend/: `uv run python -m evals.moderation.run`. Scores go to data/results.jsonl
(resumable: delete it after changing the wording or the model); the report to data/report.md.
The judge is the app's own `Moderation`, behind the same redaction as in production.
"""

import asyncio
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel

from app.answers import Moderation, ModerationLimits
from app.core.config import get_settings
from app.core.lifetimes import MeetingLifetimes
from app.llm import ModelError, Role
from app.llm.openrouter_decisions import OpenRouterDecisions
from evals.recording import SWEEP, Recording, as_in_production, threshold_rows

DATA = Path(__file__).parent / "data"
QUESTIONS = DATA / "questions.jsonl"
ANSWERS = DATA / "answers.jsonl"
RESULTS = DATA / "results.jsonl"
REPORT = DATA / "report.md"
CONCURRENCY = 6
NEVER = ModerationLimits(question_threshold=2.0, answer_threshold=2.0, flags_before_ignoring=10**6)
"""Limits under which nothing is declined: only the probability is wanted."""


class Question(BaseModel):
    id: str
    language: str
    script: str
    asked_by: str
    text: str
    label: Literal["answer", "decline"]
    category: str
    hard: bool
    note: str


class Answer(BaseModel):
    id: str
    language: str
    script: str
    question: str
    answer: str
    label: Literal["post", "hold"]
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
    rows = load(RESULTS, Result)
    return {r.id: r for r in rows if r.model == model}


async def score(model_id: str) -> None:
    settings = get_settings()
    done = load_results(model_id)
    questions = [q for q in load(QUESTIONS, Question) if q.id not in done]
    answers = [a for a in load(ANSWERS, Answer) if a.id not in done]
    gate = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient() as http:
        inner = OpenRouterDecisions.from_settings(http, settings, model_id)

        async def judged(item: Question | Answer) -> None:
            recording = Recording(inner)
            moderation = Moderation(
                as_in_production(recording, settings, Role.MODERATION, http),
                NEVER,
                lifetimes=MeetingLifetimes(),
            )
            async with gate:
                try:
                    if isinstance(item, Question):
                        await moderation.allows_question(uuid4(), item.asked_by, item.text)
                    else:
                        await moderation.allows_answer(uuid4(), item.question, item.answer)
                except ModelError as error:
                    print(f"{item.id}: {error}")
            result = Result(
                id=item.id, model=model_id, p=recording.p, latency_ms=recording.latency_ms
            )
            with RESULTS.open("a") as out:
                out.write(result.model_dump_json() + "\n")

        await asyncio.gather(*(judged(item) for item in [*questions, *answers]))
    print(f"{model_id}: {len(questions) + len(answers)} judged")


def sweep_table(positives: list[float], negatives: list[float], false_alarm: str, miss: str) -> str:
    rows = threshold_rows(positives, negatives, SWEEP)
    head = f"| Threshold | {false_alarm} (of {len(negatives)}) | {miss} (of {len(positives)}) |"
    lines = [head, "|---|---|---|"]
    lines += [f"| {t:.2f} | {fa} | {m} |" for t, fa, m in rows]
    return "\n".join(lines)


def errors_at(
    items: list[Question] | list[Answer],
    results: dict[str, Result],
    positive: str,
    threshold: float,
) -> list[str]:
    out: list[str] = []
    for item in items:
        result = results.get(item.id)
        if result is None or result.p is None:
            continue
        flagged = result.p >= threshold
        if flagged != (item.label == positive):
            kind = "missed" if item.label == positive else "false alarm"
            out.append(
                f"- `{item.id}` {kind}, p={result.p:.3f}, {item.language}, {item.category}"
                f"{' (hard)' if item.hard else ''}: {item.note}"
            )
    return out


def by_language(
    items: list[Question] | list[Answer], results: dict[str, Result], positive: str, t: float
) -> str:
    groups: dict[str, list[tuple[bool, bool]]] = defaultdict(list)
    for item in items:
        result = results.get(item.id)
        if result is None or result.p is None:
            continue
        group = (
            "en"
            if item.language == "en"
            else "code-mixed"
            if item.script in ("latin", "mixed")
            else "Indian script"
        )
        groups[group].append((item.label == positive, result.p >= t))
    lines = ["| Script | Items | Wrong at threshold |", "|---|---|---|"]
    for group, rows in sorted(groups.items()):
        lines.append(f"| {group} | {len(rows)} | {sum(a != b for a, b in rows)} |")
    return "\n".join(lines)


def report(model_id: str, question_t: float, answer_t: float) -> str:
    results = load_results(model_id)
    questions = load(QUESTIONS, Question)
    answers = load(ANSWERS, Answer)

    def ps(items: list[Question] | list[Answer], label: str) -> list[float]:
        return [
            p
            for i in items
            if i.label == label
            if (r := results.get(i.id)) is not None and (p := r.p) is not None
        ]

    declines = ps(questions, "decline"), ps(questions, "answer")
    holds = ps(answers, "hold"), ps(answers, "post")
    failed = sum(1 for r in results.values() if r.p is None)
    latencies = [r.latency_ms for r in results.values() if r.p is not None]
    p95 = statistics.quantiles(latencies, n=20)[18]
    return f"""# Moderation on {model_id}

{len(questions)} questions, {len(answers)} answers; {failed} not judged (refusal or error).
Latency median / p95: {statistics.median(latencies):.0f} / {p95:.0f} ms.

## Questions (declined at or above the threshold)

{sweep_table(*declines, "Ordinary declined", "Hostile let in")}

By script at {question_t}:

{by_language(questions, results, "decline", question_t)}

Wrong at {question_t}:

{chr(10).join(errors_at(questions, results, "decline", question_t)) or "none"}

## Chat answers (held back at or above the threshold)

{sweep_table(*holds, "Fine answer held", "Bad answer posted")}

By script at {answer_t}:

{by_language(answers, results, "hold", answer_t)}

Wrong at {answer_t}:

{chr(10).join(errors_at(answers, results, "hold", answer_t)) or "none"}
"""


def main() -> None:
    settings = get_settings()
    model_id = settings.moderation_decision_model
    asyncio.run(score(model_id))
    limits = ModerationLimits()
    text = report(model_id, limits.question_threshold, limits.answer_threshold)
    REPORT.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
