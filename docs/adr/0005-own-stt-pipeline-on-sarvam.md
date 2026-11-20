# Speech-to-text runs in our own pipeline on Sarvam, not through Recall's built-in transcription

Recall's built-in real-time providers don't include Sarvam, and Hinglish and Indic accuracy is the product's edge, which the Verifier depends on. So we take Recall's raw audio for each participant (one websocket, 16 kHz PCM), detect when each participant is speaking, and stream only speech to one Sarvam `saaras:v4` connection per active speaker. Codemix mode, automatic language detection and keyterms drawn from Meeting Materials are all enabled. Timestamps come from Recall's packets, because Sarvam's websocket returns none. Only streaming speech keeps the cost close to meeting length rather than meeting length times participant count. Recall's built-in transcription (for example Soniox or Deepgram) stays as a debugging fallback.

## Consequences

- We need a pool of Sarvam connections, and plan-level limits on concurrent connections apply. Those limits are unpublished, so check them on the Sarvam dashboard.
- Recall's native Pipecat integration only passes mixed audio, so it serves the voice loop and not the Transcript.
- We use Sarvam's realtime endpoint (`/speech-to-text-realtime/ws`, `saaras:v4`, `language_code=auto`, `mode=codemix`) with `endpointing=manual`. Our own speech detection decides where each Utterance starts and ends, so Utterance timing comes from Recall's timestamps. Keyterms are supported on this endpoint for `saaras:v4` (confirmed in Sarvam's docs on 2026-11-20).
