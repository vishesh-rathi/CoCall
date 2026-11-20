# Architecture Map

Where code lives and which way dependencies point. Read this together with `.scratch/mvp/spec.md` and `docs/adr/`.

```text
backend/src/cocall/
  config.py      Settings: the only place configuration is read
  transcript/    Utterance, Participant, UtteranceSink; Transcript storage (repository)
  speech/        AudioChunk → Utterance: speech detection, Sarvam streams, connection pool
  recall/        The only Recall.ai adapter: REST client, realtime payload parsing
  meetings/      Meeting, Owner, Delegate; access policy; join and delete use cases
  llm/           Model interface; provider adapters (Anthropic first)
  export/        Clean Export (Markdown, DOCX)
  api/           FastAPI app: HTTP routes, auth, Recall ingest websocket, Panel websocket
panel/           Next.js Companion Panel; talks only to the backend API
```

## Dependency direction

`api` → `meetings`, `export`, `recall`, `speech`, `transcript` → `transcript.model`

- `transcript.model` and `speech.model` are the shared vocabulary. They depend on nothing.
- `speech` and `recall` don't know about each other. `api` wires the pieces together: Recall audio comes in, is parsed into `AudioChunk`s by `recall`, transcribed into `Utterance`s by `speech`, and passed to an `UtteranceSink`.
- Each source of Utterances, whether the Sarvam pipeline or Recall's built-in transcription fallback, delivers to an `UtteranceSink`. Storage and live push to the Panel are sinks, composed in `api`.
- `meetings` owns authorization (`Owner` and `Delegate`). Every Panel-facing route and websocket asks `meetings` before returning Transcript data (ADR 0002).

## Runtime flow (L1)

1. The Owner signs in on the Panel and joins with a meeting URL. `meetings` creates the Meeting, and `recall` creates the bot (raw audio per participant, `retention: null`).
2. Recall streams `audio_separate_raw.data` to the backend's ingest websocket. `recall` parses each packet into an `AudioChunk`.
3. `speech` detects speech per participant and streams only speech to Sarvam, through a rate-paced pool of at most `SARVAM_MAX_CONCURRENT_STREAMS` connections. It emits `Utterance`s.
4. Sinks store each Utterance and push it to the Panel websocket for that meeting's Owner and Delegates.
