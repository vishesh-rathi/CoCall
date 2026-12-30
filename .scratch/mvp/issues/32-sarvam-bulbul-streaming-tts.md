# Sarvam Bulbul v4 Flash streaming TTS adapter

Status: ready-for-human
Layer: L4
Blocked by: none

## What

`sarvam.tts` becomes the only Sarvam TTS adapter. It uses the streaming websocket `wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v4-flash&send_completion_event=true`, authenticated by header and never by query string. Facts checked against docs.sarvam.ai on 2026-12-02:

- There is no cancel message. Stopping means closing the socket.
- Idle sockets are closed after 60 s.
- Text is buffered to `min_buffer_size`. Send `flush` at the end of each segment.
- `bulbul:v3` is still the default model, so the model must always be set.

The adapter's behaviour:

- **`TtsStream`.** Opens with `language_code`, `speaker`, `speech_sample_rate=16000`, `output_audio_codec=linear16`, `enable_preprocessing=true` (numbers, dates, PAN and similar), and `pace`/`temperature` from settings. `speak(segment_id, text)` sends the text plus `flush` and yields PCM frames tagged with that segment until the matching `final` event. `close()` abandons whatever is in flight.
- **`TtsPool`.** Keeps one warm stream per meeting with voice on, plus one spare. The spare covers an abandoned answer, which must close its stream. Keepalive is `ping` every `SARVAM_TTS_KEEPALIVE_S`. Opening goes through the same pacing as the STT pool (rate-limited openings, back off on `1003`/`429`), and `402` is logged loudly as out of credits.
- **Voices.** There is one voice per language, set in `VOICE_SPEAKERS`, a validated mapping from language code to a v4-flash speaker name, checked at startup against the codes Bulbul supports: `hi-IN en-IN bn-IN gu-IN kn-IN mr-IN pa-IN ta-IN te-IN ml-IN od-IN`.
  - `hi-IN` and `en-IN` share one `enhi` speaker, so Hinglish and English sound like the same person.
  - `ml-IN` and `od-IN` have no voices of their own and borrow one.
  - A language Bulbul doesn't speak falls back to `en-IN`.
- **Validation and timeouts.** Every server message is parsed by a pydantic model. Unknown messages are logged and skipped, and `error` raises `SarvamTtsError`. Time to first audio and characters billed are logged per segment, ids and timings only, never the text. Bounded by `SARVAM_TTS_FIRST_AUDIO_TIMEOUT_S`.
- **Pricing note.** ₹2 per 1,000 characters on Pay as you go. Add it to the spec's cost notes.

## Acceptance

- [ ] Fake-server tests cover: config sent first; segments flushed and tagged; `final` ends a segment; close mid-segment yields nothing more; reconnect after `1003`; idle keepalive; unknown messages skipped.
- [ ] A live test (skipped without `SARVAM_API_KEY`, like `test_sarvam_live`) speaks one Hindi, one Hinglish ("Next Tuesday tak proposal bhej denge") and one Tamil sentence, and records time to first audio.
- [ ] Choosing the speakers: a short listening session over candidate speakers per language. Record the choices and the reasons in Comments.

## Comments

**2026-12-02, built:**
- What's built: `app/sarvam/tts.py` (`TtsPool`, `TtsStream`, `Voices`), tested against an in-process fake server.
- Live test, run once: first audio after 221 ms (Hindi), 217 ms (Hinglish) and 228 ms (Tamil).
- Speakers were chosen from the docs by style, not by listening yet:
  - `hi-IN`, `en-IN` (and borrowed by `ml-IN`, `od-IN`): `shubh_enhi_companion`
  - `bn-IN`: `roopa_bn_conversational`
  - `gu-IN`: `pooja_gu_conversational`
  - `kn-IN`: `chetan_kn_conversation`
  - `mr-IN`: `nilesh_mr_conversation`
  - `pa-IN`: `anand_pa_conversation`
  - `te-IN`: `kavitha_te_conversation`
  - `ta-IN`: `gokul_ta_narration` (Tamil has no conversational voice)
- Still open:
  - The listening session (the last box).
  - Pace (1.0) and temperature (0.6) are constants.
  - Not verified against Sarvam: how a 1003 burst rejection arrives (the pool waits 0.2 s after config on streams opened on demand, not on warm ones), whether a 402 comes as HTTP or in-band, and whether TTS and STT share one open-rate limit.

**2026-12-05, amended (spec review P-L4-3 and P-L4-5):**
- **Pace and temperature are constants**, not settings: `_PACE = 1.0` and `_TEMPERATURE = 0.6` in `sarvam/tts.py`. They were chosen with the speakers and apply to every voice. Change them there if listening on real calls (ticket 37) says so.
- **Cloned voices** were added beyond this ticket, so an Owner can give the Agent their company's own voice. `VOICE_SPEAKER` (or a `VOICE_SPEAKERS` entry) may be a voice cloned in the Sarvam workspace (`svc-<uuid>`) instead of a Bulbul persona. `VOICE_SPEAKER` sets the voice for every language; `VOICE_SPEAKERS` overrides it per language.
  - A cloned voice streams through Instant Voice Cloning's websocket, `wss://api.sarvam.ai/voices/clone/ws?send_completion_event=true`. It uses the same wire protocol as Bulbul's, with another config.
  - Its config, checked against docs.sarvam.ai on 2026-12-05: `voice_id`, `target_language_code` (that API's name for `language_code`; extra fields are silently ignored), `pace`, `speech_sample_rate=16000`, `output_audio_codec=linear16`, and `enable_pretts=true`. `enable_pretts` is that API's text normalisation, the counterpart of Bulbul's `enable_preprocessing`. `temperature` isn't accepted for cloned voices, so it isn't sent.
  - If Sarvam refuses a voice (no such speaker or cloned voice), its language falls back to the default persona from then on (`Voices.refuse`), and the refusal is logged.
  - The endpoint is in beta.
