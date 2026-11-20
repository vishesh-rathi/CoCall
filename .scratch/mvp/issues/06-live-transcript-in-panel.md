# Live Transcript in the Companion Panel

Status: resolved
Layer: L1
Blocked by: 05

## What

Push each finalized Utterance from the backend to the Panel over a websocket, sending it only to the meeting's Owner and Delegates. Show speaker name, time and text, scrolling live. Reloading shows the full Transcript so far.

## Acceptance

- [ ] An Utterance appears in the Panel within about 3 s of the speaker finishing.
- [ ] After a reload the Panel shows the full Transcript, with nothing missing or duplicated.
- [ ] The websocket rejects anyone who isn't the Owner or a Delegate.

## Comments

**2026-11-20, resolved:** merged into integration branch `mvp-l1` from `ticket-06-live-transcript`; review fixes applied in `review-fixes`. Unverified until a live call: the ~3 s latency target end to end.
