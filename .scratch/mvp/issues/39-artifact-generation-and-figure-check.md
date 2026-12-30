# Artifact generation: structured blocks and Unsupported Figures

Status: resolved
Layer: L5
Blocked by: 38

## What

- Context: the whole Transcript up to the request, plus up to 30 passages retrieved for the request text, filtered by `meeting_id` and, unless Internal Materials are ticked, `shareable`. Only the ticked sources. No Corrections, Verdicts, web lookups or Asks.
- The model is a frontier model with a 1M-token context (`ARTIFACT_LLM_MODEL`), through the guarded, redacting model (ADR 0016, 0017). Every untrusted text goes through `llm.untrusted`.
- A schema-validated answer: title plus blocks (heading, paragraph, bullet list, table), each with the source ids it rests on. The system prompt states the length firmly (Short ~500 words, Standard ~1,500, Detailed ~3,000) and English output. The output limit sits a little above the chosen length. A cut-off or invalid answer is Failed.
- Unsupported Figures: every amount, percentage and date in block text and table cells is checked against the block's sources with `export/numbers.py`. A figure found nowhere is marked in the blocks and counted on the Version.

## Acceptance

- [x] Tests with a fake model: only ticked sources reach the prompt; Internal passages never appear when Internal is unticked; a figure missing from the sources is flagged and one present is not; a truncated or invalid answer fails the Version.

## Comments

**2026-12-14, built:**
- `artifacts.drafting.Drafter` handles context, the prompt and the schema-validated blocks. `artifacts.figures` does the Unsupported Figure check. `artifacts.writer.DocumentWriter` is now the production writer, replacing `NotYetWriting`. The Version's blocks and a copy of its passages are stored (migration `0021`).
- New setting `ARTIFACT_LLM_MODEL` (empty means `LLM_MODEL`). The model is wrapped in the guardrails and redaction like every other model. `OpenRouterModel.from_settings` takes a `timeout_s`, and the Artifact model gets 170 s, because a Detailed document runs past the default 60 s.
- `MeetingMaterials.search` takes a `limit` (30 here). `request` joins the prompt tags `llm.untrusted` escapes: a test showed that `</request>` typed in the request could close its section.
- Choices made while building:
  - Figures are checked against **all** the Artifact's sources (the request text, the ticked Transcript up to the request, the passages, and the call's dates), not each block's own citations. A wrong citation would otherwise produce false flags, and the glossary defines an Unsupported Figure against the Artifact's sources.
  - Following the glossary, only amounts (with a currency or a lakh/crore/k-style scale), percentages and dates count as figures. Plain counts ("3 options") don't.
  - "Nothing to write from" (nothing said and no Material matched) fails before any model call, and shows the reason.
  - The output limit is 4 tokens per word asked for: Short 2,000, Standard 6,000, Detailed 12,000.
- A basic DOCX layout (`artifacts.docx`) is in place so the feature works end to end now. It has the title, the "Prepared by" line, the Internal warning, the blocks, a ⚠ line under each block with flagged figures, and the AI note. Ticket 40 replaces it with the full layout.
- Tests: `tests/artifacts/test_figures.py`, `tests/artifacts/test_drafting.py`, and two end-to-end tests in `tests/api/test_artifacts.py` (a real DOCX drafted, flagged and opened; a refusal when there's nothing to write from).
