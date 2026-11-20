# Speech pipeline: speech detection per participant, then the Sarvam connection pool

Status: resolved
Layer: L1
Blocked by: 02

## What

Turn the raw audio for each participant into Utterances (ADR 0005):
- Split packets by `participant.id`.
- Run local speech detection for each participant and stream **only speech** to Sarvam.
- Open one `saaras:v4` websocket per **active** speaker (codemix mode, `language-code=unknown`) and close it after a period of silence.
- Assemble final transcripts into Utterances: speaker name, start and end time taken from Recall packet timestamps, text, and detected language.

For now, print Utterances to the console.

## Constraints (from issue 01)

- **At most 20 concurrent STT websockets** on Pay as you go. A meeting rarely has more than about 6 active speakers, so this is ample for one meeting at a time.
- **Sarvam rate-limits how fast connections are *opened*, not only how many are open.** Connections opened in a burst can be rejected (close code `1003`) well below 20, and a rejected connection is dropped, not queued. Open connections **at least about 300 ms apart**, and retry `1003` with backoff.
- **Sarvam closes a connection after 60 s with no audio** (close code `1008`). Either close the connection yourself after a silence period, or keep it alive with pings.
- Because connecting has a cost, consider **keeping a warm connection** for each participant who has spoken recently (pinged, no audio sent), and buffer the first few hundred ms of speech while a new connection opens, so the start of an Utterance isn't lost.
- Max chunk is 500 ms or 16,000 bytes. Sample rate is 16 kHz PCM, which matches Recall.
- Billing is based on audio duration. Reconcile against `session.end.audio_duration_s`.
- **Known limitation:** separate streams per participant can't tell apart several people sharing one device (a conference room). They appear as one speaker. This is accepted for the MVP.

## Acceptance

- [ ] In a 2–3 person call, every Utterance shows the right speaker.
- [ ] Silent but unmuted participants open no Sarvam connection.
- [ ] Hinglish speech comes out code-mixed and readable, not forced into one script.
- [ ] The connection pool stays at or below 20 connections, opens them at least 300 ms apart, and retries `1003` rejections with backoff. When the limit is hit it queues or degrades, and logs it, rather than crashing.
- [ ] No `1008` inactivity closes surprise the pipeline. They're avoided or handled.
- [ ] The first word of an Utterance isn't cut off when a new connection is opened.
- [ ] Log the sum of `session.end.audio_duration_s` per meeting next to meeting length, to verify that streaming only speech keeps cost close to meeting length.
- [ ] One test: stream 30 s of pure silence and check whether `audio_duration_s` counts it. This settles whether silence is billed.

## Comments

**2026-11-20, resolved:** merged into integration branch `mvp-l1` from `ticket-03-speech-pipeline`; review fixes applied in `review-fixes`. Uses Sarvam's realtime endpoint (`saaras:v4`, codemix mode, `language_code=auto`, `endpointing=manual`); see ADR 0005. Unverified until a live call: speaker attribution and Hinglish quality on real calls, Sarvam's real burst-limit behaviour, and the silence-billing test (`uv run pytest -m live -s`, needs `SARVAM_API_KEY`).
