# Voice tracer: the Agent plays audio through our Output Media page

Status: ready-for-human
Layer: L4
Blocked by: none

## What

This is the thinnest end-to-end slice of ADR 0015: backend PCM is heard in a real call. No wake detection and no answers yet.

- **Voice switch.** `Meeting.voice` is a boolean, on by default. The Owner sets it when joining (`POST /api/meetings` takes `voice`). A migration adds the column. The Panel's join form gets the switch beside the web-checks switch.
- **Bot.** With voice on, `RecallClient.create_bot` asks for the `web_4_core` variant and `output_media.camera = {kind: "webpage", config: {url}}`, and sends no `automatic_video_output`. With voice off, the bot is exactly as today. The bot is still created with `retention: null`.
- **Voice token.** Each Meeting gets its own secret voice token, separate from the ingest token. It is redacted from logs the same way, and refused once the Meeting is `ended`, `failed` or deleted.
- **The page.** The backend serves it at `/voice/{token}`: one static HTML file plus a little JS, with no framework, no meeting data and no third-party scripts.
  - It draws the "Transcribing" tile, the same image as `recall/assets/transcribing.jpg`, plus a small state line: "Say 'Hey CoCall' to ask", "Listening…" or "Speaking…".
  - It opens `wss://…/voice/{token}/ws` and plays the PCM frames it receives (16 kHz mono `linear16`) through an AudioWorklet with a small jitter buffer (`VOICE_PAGE_BUFFER_MS`, default 120).
  - It understands these control messages:
    - `state`
    - `stop` (fade out over about 30 ms, then drop the buffer)
    - `pause` and `resume` (fade, keep the buffer)
    - `duck` (lower to `VOICE_DUCK_GAIN`)
  - It reports back:
    - `ready`
    - `playing` and `drained`, each with the sequence number of the segment
    - `stopped`, with how many samples were actually played
  - It reconnects if the socket drops.
- **Backend side.** `voice.page.PageLink`, one per meeting, keeps the page's socket. If the page reconnects, the newer socket wins, as with ingest.
- **Disclosure Notice.** With voice on it reads: "CoCall is transcribing this meeting for {Owner}. Say "Hey CoCall" to ask me something." It still fits `CHAT_LIMIT`, and the Owner's name is truncated first.
- **Dev hook.** A development-only route makes the Agent play a fixed test tone (or a WAV from `tests/`) in a meeting. It isn't mounted in production.
- **Docs.** Add `voice/` to the architecture map with its dependencies, and add `voice` to the logging areas in `core.logs.AREAS`.

## Acceptance

- [ ] On a real Meet call, with voice on, the bot's tile shows the Transcribing image and state line, and the test tone is heard clearly, with no choppiness, for 60 s.
- [ ] `stop` silences playback within one audio quantum of reaching the page; the timing is logged both on the page and in the backend.
- [ ] With voice off, the bot is created exactly as before. A test asserts the request body.
- [ ] A wrong, expired or ended-meeting token gets no page and no socket.
- [ ] Recall's bot variant and its +$0.10/h are noted in the spec's cost line.

## Comments

**2026-12-02, built (awaiting the real-call checks):**
- What's built: the voice switch on join (on by default, `voice_token` column, migration 0012), the `web_4_core` bot with an `output_media` camera, and the Output Media page (`app/voice/assets/page.html`, which draws the tile itself). Also built: `VoicePages` (PCM and controls out, reports in, the newer connection takes over), the voice notice in the Disclosure Notice, token redaction, the dev-only `POST /api/meetings/{id}/voice/test-tone`, and the Panel's "Answer aloud" switch.
- Tested against real Postgres and faked Recall.
- Not tried on a real call yet. These boxes need a human: the tone heard on Meet for 60 s, and the time `stop` takes.
- The page can't be unit-tested in Python. The real call is where its AudioWorklet, autoplay in Recall's browser and the jitter buffer get checked.

**2026-12-05, amended (spec review P-L4-5):** `VOICE_PAGE_BUFFER_MS` and `VOICE_DUCK_GAIN` stay constants in `voice/assets/page.html` (a 120 ms jitter buffer and a duck gain of 0.3), not settings. They are tuned once for how Recall plays the page and nobody needs to change them per deployment. Making them settings would mean templating them into the page for no gain. If ticket 37's real calls show they need tuning, change the constants.
