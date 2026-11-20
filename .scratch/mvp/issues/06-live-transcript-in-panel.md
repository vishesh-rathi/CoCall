# Live Transcript in the Companion Panel

Status: ready-for-agent
Layer: L1
Blocked by: 05

## What

Push each finalized Utterance from the backend to the Panel over a websocket, sending it only to the meeting's Owner and Delegates. Show speaker name, time and text, scrolling live. Reloading shows the full Transcript so far.

## Acceptance

- [ ] An Utterance appears in the Panel within about 3 s of the speaker finishing.
- [ ] After a reload the Panel shows the full Transcript, with nothing missing or duplicated.
- [ ] The websocket rejects anyone who isn't the Owner or a Delegate.

## Comments
