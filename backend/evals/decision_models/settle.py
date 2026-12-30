"""Combine the script's and both labellers' labels into settled labels and a human review sheet.

Run from backend/: `uv run python -m evals.decision_models.settle`.

- Every label agrees, and none is `confidential`: settled, no review.
- Any `confidential` label, or any disagreement: a row in data/review.csv. Unanimous rows come with
  `human` filled in, to confirm; disputed rows leave it blank, to decide. Edit `human`, then rerun.
  Existing `human` values are kept across reruns.
- data/settled.jsonl holds every settled label; disputed ones without a human answer are left out.
"""

import csv
import json
from collections import Counter
from dataclasses import dataclass

from evals.decision_models.common import (
    CLAIM_KINDS,
    LABELLERS,
    REVIEW,
    SETTLED,
    LabelledUtterance,
    ModelLabel,
    load_model_labels,
    load_utterances,
)

COLUMNS = (
    "key", "question", "said", "claim", "script", "note",
    "sonnet", "sonnet_reason", "haiku", "haiku_reason", "human",
)  # fmt: skip
CALL_1_ANSWERS = ("yes", "no")


@dataclass
class Item:
    key: str
    question: str
    utterance: LabelledUtterance
    claim: str
    script: str
    votes: list[tuple[str, str]]
    """(label, reason) from each labeller, in LABELLERS order."""

    @property
    def labels(self) -> list[str]:
        return ([self.script] if self.script else []) + [label for label, _ in self.votes]

    @property
    def unanimous(self) -> str | None:
        return self.labels[0] if len(set(self.labels)) == 1 else None

    @property
    def needs_review(self) -> bool:
        return self.unanimous is None or "confidential" in self.labels


def items(utterances: list[LabelledUtterance], labels: list[dict[str, ModelLabel]]) -> list[Item]:
    result: list[Item] = []
    for u in utterances:
        if not all(u.id in by_id for by_id in labels):
            continue
        votes = [by_id[u.id] for by_id in labels]
        script = "" if u.contains_claim is None else ("yes" if u.contains_claim else "no")
        result.append(Item(
            f"{u.id}", "contains_claim", u, "", script,
            [("yes" if v.contains_claim else "no", v.reason) for v in votes],
        ))  # fmt: skip
        for n, claim in enumerate(u.claims):
            result.append(Item(
                f"{u.id}#c{n}", "claim_kind", u, claim.text, claim.label,
                [(v.claims[n].label, v.claims[n].reason) for v in votes],
            ))  # fmt: skip
    return result


def read_human() -> dict[str, str]:
    if not REVIEW.exists():
        return {}
    with REVIEW.open(newline="") as sheet:
        return {row["key"]: row["human"].strip() for row in csv.DictReader(sheet)}


def main() -> None:
    utterances = load_utterances()
    labels = [load_model_labels(m) for m in LABELLERS]
    all_items = items(utterances, labels)
    human = read_human()
    review = [i for i in all_items if i.needs_review]

    with REVIEW.open("w", newline="") as sheet:
        writer = csv.writer(sheet)
        writer.writerow(COLUMNS)
        for i in review:
            (sonnet, sonnet_reason), (haiku, haiku_reason) = i.votes
            answer = human.get(i.key) or i.unanimous or ""
            writer.writerow([
                i.key, i.question, i.utterance.line(), i.claim, i.script, i.utterance.note or "",
                sonnet, sonnet_reason, haiku, haiku_reason, answer,
            ])  # fmt: skip

    settled: list[dict[str, str]] = []
    unanswered = 0
    for i in all_items:
        allowed = CALL_1_ANSWERS if i.question == "contains_claim" else CLAIM_KINDS
        answer = human.get(i.key) or i.unanimous
        if answer is None or answer not in allowed:
            unanswered += 1
            continue
        source = "human" if human.get(i.key) else "agreement"
        settled.append({"key": i.key, "question": i.question, "label": answer, "source": source})
    SETTLED.write_text("".join(json.dumps(s) + "\n" for s in settled))

    print(f"{len(all_items)} labels; {len(review)} in {REVIEW.name}; {unanswered} still undecided")
    print_agreement(all_items)


def print_agreement(all_items: list[Item]) -> None:
    for question in ("contains_claim", "claim_kind"):
        group = [i for i in all_items if i.question == question]
        if not group:
            continue
        models = Counter(i.votes[0][0] == i.votes[1][0] for i in group)
        scripted = [i for i in group if i.script]
        with_script = [
            sum(i.votes[k][0] == i.script for i in scripted) for k in range(len(LABELLERS))
        ]
        print(f"{question}: {len(group)} items; Sonnet = Haiku on {models[True]}")
        for model, agree in zip(LABELLERS, with_script, strict=True):
            print(f"  {model} = script on {agree}/{len(scripted)}")


if __name__ == "__main__":
    main()
