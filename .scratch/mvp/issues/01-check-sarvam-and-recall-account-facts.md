# Check Sarvam and Recall account facts

Status: resolved
Layer: L1

## What

Confirm the facts the speech pipeline's design depends on. Some are only visible from your own accounts.

## Acceptance

- [x] Sarvam account in place (Pay as you go, about ₹885 credit, roughly 30 hours of streaming STT at ₹0.49/min). Concurrency limit recorded below.
- [x] Recall.ai account created and API key obtained, with $5 introductory credit (about 10 bot-hours). Startup program ($0.25/hr) not applied for yet; that's optional and can wait until there's real usage.
- [x] Raw audio per participant: **no extra Recall charge** (see Comments).
- [x] Recall region: **Tokyo, `ap-northeast-1`**.
- [x] `is_host` semantics: **not defined in Recall's docs**. The schema is `boolean | null`. Examples show Zoom `true`, and Teams `true` alongside `meeting_role: "organizer"`. Co-host coverage is undocumented. Closed as unnecessary under ADR 0002; CoCall never reads `is_host` for authorization.

## Comments

### Sarvam limits (from docs.sarvam.ai, Pricing, Credits & Rate Limits, checked 2026-11-20)

- **STT websocket streaming: 20 concurrent on Pay as you go.** Pro and Growth allow 100. Enterprise is custom. Your live numbers are on the dashboard at https://indus.sarvam.ai/rate-limits.
- **A burst limiter applies on top of that.** Sarvam limits how fast connections are *opened*. A burst can be rejected below 20, and the burst threshold isn't fixed. Rejected connections close with `1003` and are not queued. Docs suggest opening about 300 ms apart.
- Other close codes: `1008` = 60 s with no audio; `1011` = server error (retry); `4000` = bad parameters.
- REST limits on Pay as you go: STT 60 req/min, TTS 60 req/min. TTS websocket allows 60 concurrent, which is plenty for L4.
- Out of credits: HTTP `402`; over the rate limit: `429`.
- **Credits don't raise limits.** Only a plan upgrade does (Pro is ₹9,999/month, returned as credits), and limits rise immediately.
- STT billing: ₹0.49/min, billed per second **of audio duration**. The server's authoritative figure is `session.end.audio_duration_s`. The docs don't say whether streamed silence is billed, so issue 03 includes a test to settle it.

**Implication:** 20 concurrent is ample for a single meeting at a time during the MVP. The burst limiter and the 60 s inactivity timeout are the constraints that actually shape the design. They've been added to issue 03.

### Recall pricing (from the user's screenshots of recall.ai/pricing and Recall's diarization comparison)

- "Audio recordings (async & real-time)" and "Participant names and other metadata" are included features on every plan, including Pay as you go ($0.50/hr). The only usage add-ons listed are Recall's built-in transcription ($0.15/hr) and storage after 7 days ($0.05/hr). There is no line item for raw or separate audio, so **separate audio per participant costs nothing beyond the $0.50 bot-hour.**
- The "about 1.8x cost" mentioned in earlier research applies to a third-party *transcription provider* billing each stream separately. For us, that cost falls on Sarvam, and is kept down by streaming only speech (issue 03).
- The diarization comparison confirms that real-time separate streams give "perfect diarization", meaning exact participant labels, **except when several people share one device** (a conference room). That's recorded as a known MVP limitation in issue 03.
- Storage: we take audio live and don't need Recall to keep recordings. Configure bots so Recall doesn't store recordings, or let them expire within the free 7 days, to avoid storage charges.

### Recall storage default (verified 2026-11-20, docs.recall.ai/docs/storage-and-playback)

Accounts created after June 12, 2025 **keep recordings indefinitely by default**. Bots must set `recording_config.retention: null` (Zero Data Retention, which "disables recording-media storage"). Otherwise every call is stored and billed at $0.05/hr after 7 days. This is now a requirement in issue 02.

### Network latency from India (measured 2026-11-20 from the user's machine)

| Endpoint | TCP connect | TLS done | First byte |
|---|---|---|---|
| `ap-northeast-1.recall.ai` (Tokyo) | 26–47 ms | 52–73 ms | 288–552 ms |
| `api.sarvam.ai` | 22–49 ms | 47–87 ms | 70–120 ms |

Connect times to Recall Tokyo look like an edge or CDN termination point, not a true India→Tokyo round trip, which is normally around 100 ms or more. **This doesn't settle voice latency.** The meaningful measurement is end-to-end, from speech in the meeting to audio played back, and that stays an L4 measurement.
