# Architecture Map

Where code lives and which way dependencies point. Read this together with `.scratch/mvp/spec.md` and `docs/adr/`.

```text
backend/src/cocall/
  config.py      Settings: the only place configuration is read
  accounts/      User: whoever signs in; Owners and Delegates are Users
  transcript/    Utterance, Participant, UtteranceSink; Transcript storage (repository)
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

1. The Owner signs in on the Panel and joins with a meeting URL. `meetings` creates the Meeting with a secret ingest token, and `recall` creates the bot (raw audio per participant, `retention: null`, the Disclosure Notice through `chat.on_bot_join`, a "Transcribing" camera image through `automatic_video_output`).
2. Recall streams `audio_separate_raw.data` to the backend's ingest websocket at `/recall/audio/{token}`; unknown tokens are refused. The connection marks the Meeting in call, and its close marks it ended. `recall` parses each packet into an `AudioChunk`, handed on with its `MeetingId`.
3. `speech` detects speech per participant and streams only speech to Sarvam, through a rate-paced pool of at most `SARVAM_MAX_CONCURRENT_STREAMS` connections. It emits `Utterance`s.
4. Sinks store each Utterance and push it to the Panel websocket for that meeting's Owner and Delegates.
