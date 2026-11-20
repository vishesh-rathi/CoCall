# Architecture Map

Where code lives and which way dependencies point. Read this together with `.scratch/mvp/spec.md` and `docs/adr/`.

```text
backend/src/cocall/
  config.py      Settings: the only place configuration is read; APP_ENV unset means production
  bridge.py      BotPhase: what the meeting bridge reports about a bot (shared by meetings and recall)
  accounts/      User: whoever signs in; Owners and Delegates are Users
  transcript/    Utterance, Participant, UtteranceSink; Transcript storage (repository); live per-meeting hub
  speech/        AudioChunk → Utterance: speech detection, Sarvam streams, connection pool
  recall/        The only Recall.ai adapter: REST client, realtime payload parsing
  meetings/      Meeting, Owner, Delegate; access policy (roles); join, delete, status-following use cases
  llm/           Model interface; provider adapters (Anthropic first)
  export/        Clean Export (Markdown, DOCX)
  api/           FastAPI app: HTTP routes, auth (Google via Authlib), Recall ingest websocket,
                 Panel websocket
panel/           Next.js Companion Panel; talks only to the backend API, through its /api rewrite
```

## Dependency direction

`api` → `meetings`, `export`, `recall`, `speech`, `transcript` → `transcript.model`

`meetings` → `accounts.model`, `bridge`. `meetings` sends the Agent and asks after it through its own `MeetingBridge` protocol (`create_bot`, `bot_phase`, `leave`). `recall.RecallClient` satisfies it directly: `api` constructs it with the transcription setting and passes it in, so `meetings` never imports `recall`. `recall` maps Recall's status codes to the neutral `bridge.BotPhase`.

- `transcript.model`, `speech.model` and `bridge` are the shared vocabulary. They depend on nothing.
- `speech` and `recall` don't know about each other. `api` wires the pieces together: Recall audio comes in, is parsed into `AudioChunk`s by `recall`, transcribed into `Utterance`s by `speech`, and passed to an `UtteranceSink`.
- Each source of Utterances, whether the Sarvam pipeline or Recall's built-in transcription fallback, delivers to an `UtteranceSink`. Storage and live push to the Panel are sinks, composed in `api`.
- `meetings` owns authorization (`Owner` and `Delegate`). Every Panel-facing route and websocket asks `meetings` before returning Transcript data (ADR 0002). The one check is `meetings.access.can_view`; routes reach it through `Meetings.visible_to` and `Meetings.get_for`, which answer 404 alike for missing and forbidden meetings. Owner-only operations (managing Delegates, deleting) also pass `meetings.access.can_manage`; a Delegate who fails it gets 403. `api.deps.meeting_access_errors` is the one mapping of those refusals to 404 and 403, and `meetings.access.role_of` gives the viewer's `Role`.

## Runtime flow (L1)

1. The Owner signs in on the Panel and joins with a meeting URL. `meetings` creates the Meeting with a secret ingest token, and `recall` creates the bot (raw audio per participant, `retention: null`, the Disclosure Notice through `chat.on_bot_join`, a "Transcribing" camera image through `automatic_video_output`). The Meeting is then `joining`. `TRANSCRIPTION_SOURCE` is decided in one place, `api.app` (ADR 0005): it builds the `RecallTranscription` (or none, for Sarvam) once, gives it to `RecallClient` to configure the bot, and uses it to choose how the ingest websocket is read.
2. **Status.** The bridge's own report of the bot is the source of truth. `Meetings.follow_agents`, started in the app's lifespan and cancelled at shutdown, polls every `BOT_STATUS_POLL_S` the bot of each `joining` or `in_call` Meeting, read afresh each round so Meetings active before a restart are followed too. Polling, because Recall's status webhooks need per-region dashboard setup. `IN_CALL` moves the Meeting to `in_call`; `LEFT` moves it to `ended` if it was in call and `failed` if the bot never got in (refused, waiting-room timeout); `FAILED` (Recall's `fatal`) moves it to `failed`. `ended` and `failed` are final. Deleting a Meeting asks the bot to leave unless the bridge reports it already gone; if a bot in the call can't be made to leave, the Meeting is kept (502).
3. Recall streams realtime events to the backend's ingest websocket at `/recall/realtime/{token}`; unknown tokens and Meetings already `ended` or `failed` are refused. Audio arriving also marks the Meeting in call, but a closed connection decides nothing: Recall may reconnect. `api.transcription` reads each connection one of two ways:
   - **Sarvam (default):** `recall` parses each `audio_separate_raw.data` packet into an `AudioChunk`, fed to the one `SpeechPipeline` the process shares. `speech` detects speech per participant and streams only speech to Sarvam, through a rate-paced pool of at most `SARVAM_MAX_CONCURRENT_STREAMS` connections. When the connection closes, the audio ends and the pipeline gets a short grace period to deliver its last Utterances. Each connection's `MeetingSpeechReport` is added to the Meeting's running total, which is logged (in process).
   - **Recall fallback:** `RecallTranscriptReader` turns `transcript.data` events into Utterances.
4. The sink, `StoredThenPushed`, stores each Utterance through `TranscriptRepository.store`, which gives it its id (the `utterances` row id), then hands it to `transcript.live.LiveTranscripts`, an in-process per-meeting publish/subscribe hub.
5. The Panel's meeting page opens `/api/meetings/{id}/transcript/live`. The websocket reads the session cookie, asks `Meetings.get_for`, and closes with 1008 for anyone but the Owner and Delegates. It subscribes, sends `subscribed`, then each Utterance. The Panel then fetches `GET /api/meetings/{id}/transcript` and merges the two by Utterance id. Because the fetch happens after the subscription is live, no gap is possible, and the merge removes the overlap. A dropped connection reconnects and does the same again. A subscriber that falls behind is closed with 1013 rather than silently skipping Utterances.

6. **Export** (`GET /api/meetings/{id}/export?format=markdown|docx&translation=…`) asks `Meetings.get_for`, reads the stored Transcript, and passes it to `export.clean_export` with the app's one `llm.Model`. `export` groups Utterances into speaker turns, cleans them in bounded, concurrent model requests (a cut-off answer is retried in halves), and keeps any turn whose figures (a number in digits with its scale or unit word, such as "20 lakh" or "18%") the model changed exactly as spoken. Nothing is written back (ADR 0004).

`export` → `llm`, `transcript.model`. `llm.AnthropicModel` is the only module that imports the Anthropic SDK; it passes the key and base URL from `Settings` explicitly so ambient `ANTHROPIC_*` variables are never used.

The hub is per process. Running more than one backend process would need a shared broker in its place.
