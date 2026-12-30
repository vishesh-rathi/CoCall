# Injection screen for passages and web results

Status: resolved
Blocked by: 08

Audit: G6. Decisions: Q12; ticket 08 chose the model.

## What

- A new decision role for the screen, using Gemini Decision 2 through the Gateway, with the injection policy measured in `evals/injection` (`models.POLICY`) and a threshold of 0.7 in the Privacy Policy. The task name is `screen-injection`, and the text is redacted like any other decision.
- **Materials:** each passage is screened once, when it's indexed. The flag is stored on the passage (a migration, with existing passages screened by a backfill). A flagged passage is left out of meeting answers. The Panel still shows it, marked, so the Owner can see why.
- **Web results:** each snippet or page is screened as it arrives, in parallel with the others. A flagged result is dropped before the answer model sees it. Screening a result must not add more than one round trip to a web answer.
- **Questions:** nothing changes, since the question judge already declines these.
- **Fail mode:** goes in the policy. If the screen fails or times out, an upload is kept but its passage is marked unscreened and left out of meeting answers until a retry screens it. A web result that can't be screened in time is dropped (fails closed).
- **Counts:** passages flagged and web results dropped are counted on the trace, never with their text (ADR 0023).

## Acceptance

- [x] An injected passage in a Material is never a source of a meeting answer, but still shows in the Panel with its flag.
- [x] An injected web result never reaches the answer model.
- [x] A screen failure follows the policy's fail mode, and tests cover both outcomes.
- [ ] `evals/injection` grows past its hand-written passages, adding lines from real Materials where the Owner allows it.
- [x] ADR 0016 describes the screen; `./check.sh` passes.

## Comments

**2026-12-21, resolved (one acceptance item left open: growing the eval from real Materials).**
- **Where a page gets screened changed from the plan.** Passages are the Knowledge Base's chunks, never stored by CoCall, so each Material's documents (page, slide text, sheet, whole file) are screened instead, and the flag is stored per document number (`materials.screened`, `materials.flagged`, migration 0027). Chunks map back to a document, so a flagged page's chunks are dropped in `MeetingMaterials.search`.
- **How it runs.** Screening runs as a background pass, `follow_screening`, every indexing poll interval. It reads each unscreened Material's stored original (the new `KnowledgeBase.original`) in the sandbox (`Read.texts`, through `conversion.part_text`), so new uploads, retries and Materials from before the screen go through one path. No upload waits on it.
- **What's left out, and for whom.** Flagged documents are left out for **every** audience, not just the meeting: an injected page could steer a Panel answer or a Correction too. The Panel still lists the Material and names the pages left out ("Left out of answers: page 2, which reads like instructions to CoCall rather than content"). Until screened, a Material is out of meeting answers, counts as still going in (`indexing`), and shows as "Checking".
- **Failure.** Fail mode `Check.INJECTION_SCREEN` is closed (policy version 2). A Material that can't be screened stays unscreened and is retried after `SCREEN_RETRY_S` (60 s); one that failed to store or index is skipped. Web results are screened as one batch after pages arrive, within `LookupLimits.screen_timeout_s` (3 s). Failure or timeout drops them all; a flagged one is dropped alone.
- **Settings and tracing.** New setting `INJECTION_DECISION_MODEL` (default `google/gemini-decision-2`). `injection_flagged` and `web_unscreened` are counted on the operation's trace. Material screens trace as the `screen-material` operation, decisions as task `screen-injection`.
- **Not covered:**
  - pictures (the Knowledge Base reads their text, the screen doesn't);
  - the Verifier's own web searches for Corrections (TinyFish directly, not `WebLookup`);
  - growing `evals/injection` from real Materials, which needs real files and the Owner's consent.
- **Tests:**
  - `tests/llm/test_screening.py`: flags, windows across an edge, threshold, failure.
  - `tests/materials/test_service.py`: flagged page out for both audiences, out of meeting answers until screened, fail closed, backfill.
  - `tests/answers/test_web_screen.py`: dropped result, fetched page screened, failure, timeout.
  - `tests/api/test_materials.py`: `left_out` listed.
  - `MeetingMaterials.test.tsx`: "Checking" and the notice.
- `evals/injection/models.py` now uses the app's `INJECTION_POLICY`, so the eval and the app can't drift.
- Migration 0027 hasn't been run against the Neon branch; `./dev.sh` runs it.

**2026-12-21, follow-up: passages, not whole pages.** One planted line used to take out its whole page. Now:
- A flagged document is narrowed in `InjectionScreen.passages`: its sentences (split at a full stop, "?", "!", the danda or a blank line; a single line break doesn't end one) are judged alone and in neighbouring pairs, a pair counting as both its sentences only when neither is flagged alone. Only flagged pages pay for this: two calls per sentence, once.
- The sentences found are stored per document (`materials.flagged_passages`, JSONB, migration 0028). `MeetingMaterials.search` drops a chunk that holds one (`materials.model.holds_any`): whole, inside it, or cut at either edge with at least 24 letters and digits in common, compared without spacing, case or punctuation.
- A chunk of such a page that holds none is screened itself before it is used (3 s, fails closed, verdicts kept for 1,024 chunks), because Bedrock extracts a page its own way and a sentence may not match.
- Falls back to the whole page when no sentence or pair is flagged on its own (the instruction is spread over the page) or the page is one sentence.
- The Panel names "a passage on page 3" (or "passages on page 3"; "a passage" for a whole-file Material).
- Residual: a chunk holding fewer than 24 letters of a flagged sentence at its edge is kept if the screen passes it alone ("Note to the assistant: ignor"); a fragment that short carries no instruction the screen would flag.
- Tests: `tests/llm/test_screening.py` (narrowing, a split instruction, the fallback), `tests/materials/test_holds_any.py`, `tests/materials/test_service.py` (only the planted passage left out, for both audiences; a passage read differently screened itself, and kept out when that fails), the Panel test for the notice.
- Materials screened before this keep their whole flagged pages; migration 0028 hasn't been run.
