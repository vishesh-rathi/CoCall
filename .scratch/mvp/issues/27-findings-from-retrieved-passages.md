# Verdicts from retrieved passages: Findings and Citations

Status: done
Layer: L3a
Blocked by: 23, 26

## What

The judge (ticket 17) stops reading every Material and judges each Claim against passages retrieved for it, through the one search function from ticket 23, with `Audience.PANEL`. A short, focused input is also our best protection against false Corrections.

- **Findings, not just Verdicts.** Each Claim gets one **Finding** per Source, each with its Citation:
  - Here, only the Materials Finding exists. The web Finding comes in ticket 29.
  - A Finding is one of Supported, Contradicted or Unverifiable.
  - Its Citation is the Material, page/slide/sheet, the retrieved passage, and the quote.
  - The Verdict is computed from the Findings. With one Finding, the Verdict equals it. Store both.
- **Quote guard:** the quote must be found in the cited **retrieved passage**, compared as today (NFKC, casefold, whitespace collapsed). Otherwise the Finding is downgraded to Unverifiable. The passage must also be one that was actually retrieved for this Claim.
- **When a Correction is made:** a Contradicted Finding needs high confidence and a correction sentence, as today.
- **Indexing:** a Claim judged while any of the meeting's Materials is Indexing and found Unverifiable is re-judged once that Material is ready.
- **Panel:**
  - Corrections and ✓ (ticket 18) show the Citation: the Material, page, and the passage with the quote highlighted.
  - The Citation links to the original file at that page.

## Acceptance

- [x] A Claim contradicted by page 300 of a 500-page PDF yields a Correction citing page 300 and showing the passage.
- [x] A quote that isn't in the retrieved passage never becomes a Correction.
- [x] A Claim first judged during Indexing is judged again once the Material is ready.
- [x] Findings and the Verdict are stored, go live on the websocket, and are returned by `GET /api/meetings/{id}/verdicts`.

## Comments

**2026-12-01: implemented**

Implemented: Findings and the combined Verdict are stored together (JSONB `findings` on `verdicts`). The judge reads the best 8 retrieved passages, and the quote must be in a passage really retrieved. A Claim left Unverifiable while a Material was Indexing is judged again when that Material is Ready.

**2026-12-18: subject gate before a Correction**

A contradiction from the Materials becomes a Correction only if a decision model (Gemini Decision 2, `SUBJECT_THRESHOLD` 0.9) agrees the quote is about the same plan, product, period and kind of figure as the Claim (ADR 0020). On `backend/evals/same_subject`'s 100 would-be Corrections, no false Correction gets through and 17 of 50 real ones are lost. The live L3 test still catches 8 of 10 with none false.
