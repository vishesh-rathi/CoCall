# Keyterms from Meeting Materials into speech-to-text

Status: resolved
Layer: L2
Blocked by: 12

## What

On upload, the model picks the names, product terms and jargon in a Material that speech-to-text is likely to get wrong (at most 50 per Material, each at most 64 characters). Every Sarvam stream opened for that meeting passes the meeting's keyterms (at most 50, spread across its Materials) as Sarvam's `keyterms` query parameter. Streams opened after an upload pick up its terms, so uploading mid-call helps from the next stream.

A keyterm failure never blocks an upload: the Material is stored without keyterms and the failure logged.

## Acceptance

- [ ] Sarvam streams for a meeting with Materials carry its keyterms; meetings without Materials send none.
- [ ] No more than 50 terms, none over 64 characters, ever reach Sarvam.

## Comments

**2026-11-21, resolved:** built on `mvp-l1` (uncommitted), with tests against real Postgres and faked model, Recall and Sarvam. Not yet tried on a real call: that is ticket 16.
