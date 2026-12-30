"""The ticket 25 results table, from settled labels and each candidate's raw results.

Run from backend/: `uv run python -m evals.decision_models.report`. Writes data/results/report.md.
"""

import json
import math
import statistics
from dataclasses import dataclass

from evals.decision_models.common import RESULTS, SETTLED, load_utterances
from evals.decision_models.decisions import CANDIDATES, INR_PER_USD, Candidate
from evals.decision_models.score import UtteranceResult, results_path

WEB_THRESHOLD = 0.9


@dataclass
class Scored:
    """One labelled decision: the settled label and the model's probability."""

    label: str
    p: float
    hinglish: bool


def load_settled() -> dict[str, str]:
    lines = [json.loads(line) for line in SETTLED.read_text().splitlines() if line.strip()]
    return {row["key"]: row["label"] for row in lines}


def load_results(candidate: Candidate) -> dict[str, UtteranceResult]:
    path = results_path(candidate)
    if not path.exists():
        return {}
    lines = path.read_text().splitlines()
    results = [UtteranceResult.model_validate_json(line) for line in lines if line]
    return {r.id: r for r in results}


def call_1_rows(scored: list[Scored]) -> list[str]:
    chit_chat = sorted(s.p for s in scored if s.label == "no")
    claims = [s.p for s in scored if s.label == "yes"]
    if not chit_chat or not claims:
        return ["n/a", "n/a", "n/a"]
    # Lowest threshold that drops at least half the chit-chat (an Utterance is dropped if p < t).
    half = chit_chat[math.ceil(len(chit_chat) / 2) - 1] + 1e-9
    missed = sum(p < half for p in claims)
    # Highest threshold that misses no Claim, and how much chit-chat it still drops.
    safe = min(claims)
    dropped = sum(p < safe for p in chit_chat)
    return [
        f"{half:.3f}",
        f"{missed}/{len(claims)}",
        f"{safe:.3f} (drops {dropped}/{len(chit_chat)})",
    ]


def call_2_rows(scored: list[Scored]) -> list[str]:
    confidential = [s.p for s in scored if s.label == "confidential"]
    public = [s.p for s in scored if s.label == "public_checkable"]
    if not confidential or not public:
        return ["n/a", "n/a", "n/a", "n/a"]
    leaks = sum(p >= WEB_THRESHOLD for p in confidential)
    cleared = sum(p >= WEB_THRESHOLD for p in public)
    safe = max(max(confidential) + 1e-6, WEB_THRESHOLD)
    cleared_safe = sum(p >= safe for p in public)
    return [
        f"{leaks}/{len(confidential)}",
        f"{cleared}/{len(public)}",
        f"{max(confidential):.3f}",
        f"{safe:.4f} → {cleared_safe}/{len(public)}",
    ]


def model_rows(candidate: Candidate, settled: dict[str, str], hinglish_only: bool) -> list[str]:
    utterances = {u.id: u for u in load_utterances()}
    results = load_results(candidate)
    call_1: list[Scored] = []
    call_2: list[Scored] = []
    latencies: list[float] = []
    tokens = 0
    counted = 0
    for uid, result in results.items():
        utterance = utterances[uid]
        is_hinglish = utterance.language == "hinglish"
        if hinglish_only and not is_hinglish:
            continue
        counted += 1
        tokens += result.input_tokens + sum(c.input_tokens for c in result.claims)
        latencies += [result.latency_ms] + [c.latency_ms for c in result.claims]
        if uid in settled and result.p_claim is not None:
            call_1.append(Scored(settled[uid], result.p_claim, is_hinglish))
        for n, claim in enumerate(result.claims):
            key = f"{uid}#c{n}"
            if key in settled and claim.probabilities is not None:
                p_public = claim.probabilities["public_checkable"]
                call_2.append(Scored(settled[key], p_public, is_hinglish))
    if not counted:
        return [candidate.model] + ["n/a"] * 9
    usd = tokens / counted * 1000 * candidate.usd_per_million_input / 1e6
    p95 = statistics.quantiles(latencies, n=20)[18] if len(latencies) >= 20 else max(latencies)
    return [
        candidate.model,
        *call_1_rows(call_1),
        *call_2_rows(call_2),
        f"{statistics.median(latencies):.0f} / {p95:.0f}",
        f"${usd:.4f} (₹{usd * INR_PER_USD:.2f})",
    ]


HEADER = (
    "| Model | Call 1 threshold (drops ≥½ chit-chat) | Claims missed there "
    "| Highest no-miss threshold | Confidential ≥0.9 (must be 0) | Public ≥0.9 "
    "| Highest confidential P(public) "
    "| 0-leak threshold → public cleared | Latency ms median / p95 | Cost per 1,000 Utterances |\n"
    "|---|---|---|---|---|---|---|---|---|---|"
)


def table(settled: dict[str, str], hinglish_only: bool) -> str:
    rows = [model_rows(c, settled, hinglish_only) for c in CANDIDATES]
    return HEADER + "\n" + "\n".join("| " + " | ".join(r) + " |" for r in rows)


def main() -> None:
    settled = load_settled()
    report = (
        "# Decision model comparison (ticket 25)\n\n"
        f"Settled labels: {len(settled)}. Call 2 probability is P(public_checkable).\n\n"
        f"## All Utterances\n\n{table(settled, False)}\n\n"
        f"## Hinglish only\n\n{table(settled, True)}\n"
    )
    (RESULTS / "report.md").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
