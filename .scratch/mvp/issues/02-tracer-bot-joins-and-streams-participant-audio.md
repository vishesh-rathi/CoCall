# Tracer: bot joins a Meet call and streams audio per participant

Status: resolved
Layer: L1
Blocked by: 01 (resolved)

## What

The thinnest end-to-end slice. A Python script takes a meeting URL and creates a Recall bot named "CoCall" with `recording_config.audio_separate_raw` and a websocket `realtime_endpoints` entry for `audio_separate_raw.data`. A FastAPI websocket receives the packets and logs `participant.name`, timestamp and buffer size for each one. Test on Google Meet first.

Reference: https://docs.recall.ai/docs/how-to-get-separate-audio-per-participant-realtime

## Acceptance

- [ ] `python -m cocall.join <meet-url>` sends the bot into the call.
- [ ] In a call with you and one other person, packets arrive tagged with each person's name.
- [ ] The bot leaves cleanly when the call ends or on Ctrl-C.
- [ ] A Recall webhook or poll reports bot status (joining, in call, done).
- [ ] The bot is created with `recording_config.retention: null` (Zero Data Retention). This account's default is to keep recordings indefinitely (see issue 01).
- [ ] All Recall calls go to the region base URL from config (`https://ap-northeast-1.recall.ai/api/v1/`).

## Comments

**2026-11-20, resolved:** merged into integration branch `mvp-l1` from `ticket-02-recall-tracer`; review fixes applied in `review-fixes`. The `cocall.join` CLI was later replaced by joining from the Panel (ticket 05). Bot status is now polled from Recall by a background watcher (review fixes). Unverified until a live call: the bot entering a real Meet call, packets tagged with real names, a clean leave, and real status transitions.
