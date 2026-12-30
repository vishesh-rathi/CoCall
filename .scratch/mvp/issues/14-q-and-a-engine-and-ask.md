# Q&A engine and the Ask box

Status: resolved
Layer: L2
Blocked by: 12

## What

One Q&A engine answers questions from the Transcript so far and the meeting's Materials, with the Materials placed first in the model's context and cached. Who is asking decides what it may see:

- **In the meeting** (Invocations): the Transcript and **Shareable** Materials only. Internal Materials are never put in the context, so no prompt can draw them out.
- **In the Panel** (Asks, Owner and Delegates only): the Transcript and all Materials.

The engine says plainly when the answer isn't in the Transcript or Materials rather than guessing. The Panel gets an Ask box; each answer shows under its question for that browser session.

## Acceptance

- [ ] An Ask can be answered from an Internal Material; an in-meeting answer to the same question cannot, because that Material never reaches the model.
- [ ] A question with no answer in the sources gets "not in the call or Materials", not an invention.
- [ ] Only the Owner and Delegates can Ask.

## Comments

**2026-11-21, resolved:** built on `mvp-l1` (uncommitted), with tests against real Postgres and faked model, Recall and Sarvam. Not yet tried on a real call: that is ticket 16.

**2026-12-01:** Materials in context are superseded by ADR 0010 and ticket 23 (answers from retrieved passages, with Citations).

**2026-12-05:** each answer now outlives the browser session: Asks are kept per person on the server, as a conversation, with a Clear button. The decision and how purging covers it are in ADR 0018.
