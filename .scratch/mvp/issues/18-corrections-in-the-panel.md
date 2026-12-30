# Corrections and ✓ in the Panel

Status: resolved
Layer: L3
Blocked by: 17

## What

The Panel shows each Correction next to the Utterance it corrects and in a Corrections list: the Claim, what the Material says, and the quote with its Material's name. Supported Claims get a ✓ next to their Utterance, with the quote on hover. Corrections arrive live over the Transcript websocket and are caught up after reconnects like Utterances. Nothing is ever posted to the meeting (ADR 0003).

## Acceptance

- [ ] A Correction appears in the Panel within seconds of the Utterance, for the Owner and Delegates only.
- [ ] Reloading the page shows the same Corrections and ✓ marks.

## Comments

**2026-11-21, resolved:** built on `mvp-l1` (uncommitted), covered by component tests. Not yet seen in a browser or on a real call: that is ticket 19.

**2026-12-04, amended (review P-L3-4):** alerts beyond the Panel are allowed only content-free, per ADR 0003's amendment. A desktop notification (opt-in, background tab only) reads "CoCall" / "New correction in your panel", with no Claim, Correction, quote or speaker; the tab title shows the unread count, e.g. "(2) …". In-page toasts in the Panel still show the Correction. Covered by `components/verdicts/Verdicts.test.tsx` ("nudges a reader in another tab …").
