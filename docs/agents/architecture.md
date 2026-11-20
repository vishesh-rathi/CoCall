# Architecture Map

Where code lives and which way dependencies point. Read this together with `.scratch/mvp/spec.md` and `docs/adr/`.

```text
backend/src/cocall/
  config.py      Settings: the only place configuration is read
  accounts/      User: whoever signs in; Owners and Delegates are Users
  transcript/    Utterance, Participant, UtteranceSink; Transcript storage (repository); live per-meeting hub
  speech/        AudioChunk → Utterance: speech detection, Sarvam streams, connection pool
  recall/        The only Recall.ai adapter: REST client, realtime payload parsing
  meetings/      Meeting, Owner, Delegate; access policy; join and delete use cases
  llm/           Model interface; provider adapters (Anthropic first)
  export/        Clean Export (Markdown, DOCX)
  api/           FastAPI app: HTTP routes, auth (Google via Authlib), Recall ingest websocket,
                 Panel websocket
panel/           Next.js Companion Panel; talks only to the backend API, through its /api rewrite
```

## Dependency direction

`api` → `meetings`, `export`, `recall`, `speech`, `transcript` → `transcript.model`

`meetings` → `accounts.model`. `meetings` sends the Agent through its own `MeetingBridge` protocol, which `recall.RecallClient` satisfies; `api` passes one in, so `meetings` never imports `recall`.

- `transcript.model` and `speech.model` are the shared vocabulary. They depend on nothing.
- `speech` and `recall` don't know about each other. `api` wires the pieces together: Recall audio comes in, is parsed into `AudioChunk`s by `recall`, transcribed into `Utterance`s by `speech`, and passed to an `UtteranceSink`.
- Each source of Utterances, whether the Sarvam pipeline or Recall's built-in transcription fallback, delivers to an `UtteranceSink`. Storage and live push to the Panel are sinks, composed in `api`.
- `meetings` owns authorization (`Owner` and `Delegate`). Every Panel-facing route and websocket asks `meetings` before returning Transcript data (ADR 0002). The one check is `meetings.access.can_view`; routes reach it through `Meetings.visible_to` and `Meetings.get_for`, which answer 404 alike for missing and forbidden meetings. Owner-only operations (managing Delegates, deleting) also pass `meetings.access.can_manage`; a Delegate who fails it gets 403.

## Runtime flow (L1)

1. The Owner signs in on the Panel and joins with a meeting URL. `meetings` creates the Meeting with a secret ingest token, and `recall` creates the bot (raw audio per participant, `retention: null`, the Disclosure Notice through `chat.on_bot_join`, a "Transcribing" camera image through `automatic_video_output`). `RecallTranscription.from_settings` is the one switch (ADR 0005): `api` builds it once and uses it both to configure the bot and to choose how the ingest websocket is read.
2. Recall streams realtime events to the backend's ingest websocket at `/recall/realtime/{token}`; unknown tokens are refused. The connection marks the Meeting in call, and its close marks it ended. `api.transcription` reads each connection one of two ways:
   - **Sarvam (default):** `recall` parses each `audio_separate_raw.data` packet into an `AudioChunk`, fed to the one `SpeechPipeline` the process shares. `speech` detects speech per participant and streams only speech to Sarvam, through a rate-paced pool of at most `SARVAM_MAX_CONCURRENT_STREAMS` connections. When the connection closes, the audio ends and the pipeline gets a short grace period to deliver its last Utterances.
   - **Recall fallback:** `RecallTranscriptReader` turns `transcript.data` events into Utterances.
3. The sink, `StoredThenPushed`, stores each Utterance through `TranscriptRepository.store`, which gives it its id (the `utterances` row id), then hands it to `transcript.live.LiveTranscripts`, an in-process per-meeting publish/subscribe hub.
4. The Panel's meeting page opens `/api/meetings/{id}/transcript/live`. The websocket reads the session cookie, asks `Meetings.get_for`, and closes with 1008 for anyone but the Owner and Delegates. It subscribes, sends `subscribed`, then each Utterance. The Panel then fetches `GET /api/meetings/{id}/transcript` and merges the two by Utterance id. Because the fetch happens after the subscription is live, no gap is possible, and the merge removes the overlap. A dropped connection reconnects and does the same again. A subscriber that falls behind is closed with 1013 rather than silently skipping Utterances.

5. **Export** (`GET /api/meetings/{id}/export?format=markdown|docx&translation=…`) asks `Meetings.get_for`, reads the stored Transcript, and passes it to `export.clean_export` with the app's one `llm.Model`. `export` groups Utterances into speaker turns, cleans them in bounded, concurrent model requests (a cut-off answer is retried in halves), and keeps any turn whose numbers the model changed exactly as spoken. Nothing is written back (ADR 0004).

`export` → `llm`, `transcript.model`. `llm.AnthropicModel` is the only module that imports the Anthropic SDK; it passes the key and base URL from `Settings` explicitly so ambient `ANTHROPIC_*` variables are never used.

The hub is per process. Running more than one backend process would need a shared broker in its place.
