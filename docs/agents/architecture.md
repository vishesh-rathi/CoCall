# Architecture Map

Where code lives and which way dependencies point. Read this together with `.scratch/mvp/spec.md` and `docs/adr/`.

```text
backend/
  app/           The backend's code, one package (`app`); imports are `from app.<module> import ...`
    main.py      The app: `create_app` mounts the routers listed in
                 `api.routes`, and its lifespan composes the
                 services inside one Recall client, one shared `httpx.AsyncClient` and the
                 background task group; `serve` is uvicorn's factory (logging to the rotating file, then `create_app`)
    providers.py Which vendor does each job: the only module that names them, and what each needs
                 in production (ADR 0025; how to switch: `docs/agents/providers.md`)
    core/        Process-wide infrastructure, no domain knowledge:
      identity.py  Who a request comes from: `Identity`, and the `Authenticator` `clerk` satisfies
      audit.py   The Trash's 7-day retention (`retained_since`) and the atomic row deletion and purge record
      locks.py   KeyedLocks shares a lock among active callers for one key. Meeting file
                 writes and permanent deletion use the same per-meeting lock.
      config.py  Settings: the only place configuration is read: service keys, URLs, models,
                 voice catalogue and plan/cost limits, each a validated environment variable (see
                 .env.example); APP_ENV unset means production. Tuning is not here (see Configuration)
      rate_limit.py  RateLimiter: in-process sliding windows (joins, uploads, Asks, Invocations, TinyFish)
      db.py      SQLAlchemy engine, session factory and declarative `Base`; `writing_for_meeting`,
                 which locks a present meeting for the write and raises `MeetingGoneError` (404) for a missing or trashed meeting,
                 `the_only_backend`, the advisory lock that stops a second worker or instance starting
      logs.py    Logging: one rotating file, one handler per area of the codebase (see Logging);
                 `shape_of`, a validation error described without the payload's values
      tracing.py `operation`: one unit of work (an Ask, a spoken answer, a check of an
                 Utterance) traced with its model requests, the meeting its session; a no-op until
                 `main` installs `llm.LangfuseTracer` (ADR 0023)
      chat.py    `fit_chat`: the one rule for cutting text to a chat limit (at a sentence in its
                 back half, else a word, ending "…"), for chat answers and spoken answers moved to chat
      background.py  `in_background`: work started in a task group, its failure logged, never
                 the group's
      meeting_lookups.py  `MeetingFlag`, `PrivateNames`, `MeetingName`, `OwnerName`: the narrow
                 per-meeting lookups services take as callables, filled in `main`
      lifetimes.py  `MeetingLifetimes`: each meeting's life in the process (live or over, voice
                 and chat `Mute`), the per-meeting dicts services `keep` with it and the wind-downs
                 they subscribe `when_over`; one instance, built in `main` (see Meeting lifetimes)
      currencies.py  Every currency CoCall reads, in one table (sign, codes, spoken words, digit
                 grouping); every pattern that finds an amount is derived from it, so a
                 new currency is one row
      web.py     The `WebSearch` protocol, its result types and errors, and the domain helpers
                 shared by answers and the Verifier
      figures.py Numbers in text read one way ("6.50" = "6.5", "४०" = "40", "1 crore 20 lakh" =
                 ₹1.2 crore, "40 to 50 lakh", "two and a half crore"): the one figure comparison
                 behind the answer guardrails, Web Lookup privacy and the Verifier
      headed_figures.py  Amounts whose unit a document gives once, in a heading, column or row label
      dates.py   Dates, days and times of day read one way, for the export's number guard,
                 Artifacts and the answer guardrails
      sentences.py  Where sentences end in text that arrives a piece at a time, for whoever screens
                 or speaks it
    bridge.py    BotPhase, ChatMessage, CHAT_LIMIT: what the meeting bridge reports about a bot and relays from
                 meeting chat (shared by meetings, recall and invocations)
    accounts/    User: whoever signs in; Owners and Delegates are Users
    transcript/  Utterance, Participant, Script, UtteranceSink; Transcript storage (repository);
                 `live`: the one feed per meeting of what its Panels hear of; the sink that adds each Utterance's code-mixed text
    speech/      AudioChunk → Utterance: speech detection (where Utterances end); `recognition` is
                 what it needs of a speech-to-text service, which `sarvam.stt` satisfies
    sarvam/      The only Sarvam adapter: realtime STT streams and their rate-paced pool (`stt`),
                 transliteration to Latin script (`transliteration`), Bulbul v4 Flash streaming
                 TTS with two warm streams per voice meeting (`tts`, ADR 0015); `connection` is how both
                 websockets are opened, paced apart, retried and refused
    recall/      The only Recall.ai adapter: REST client (bots, chat), realtime payload parsing
                 (audio, Recall transcripts, chat messages, in the envelope `realtime` defines),
                 offered as `bridge.BridgeMessages` by `messages`
    meetings/    Meeting, Owner, Delegate, MeetingPhase; access policy (roles); join, delete,
                 status-following use cases; tells `core.lifetimes` when a call ends
    clerk/       The only Clerk adapter: verifies the `__session` token (Clerk's JWKS) and reads
                 the user's verified primary email and name from Clerk's Backend API (ADR 0009)
    llm/         Model interface (schema-validated answers) and decision-model interface;
                 `Gateway`: the only way `main` gets a model, by `Role` (answers for the
                 meeting or the Panel, careful, fast, Artifact, voice, each gate and moderation), wrapped
                 in the guardrails (ADR 0016) and redaction under `privacy.POLICY`, restoring
                 for the role's audience (ADR 0017, ADR 0024); nothing outside `llm` imports the
                 adapters or wrappers (import contract); `untrusted` for prompt builders
                 (calibrated probabilities). `openai_compatible` is the one language-model adapter;
                 `providers` says which service it talks to (`LLM_PROVIDER`, ADR 0025). Decisions come
                 from `openrouter_decisions` (ADR 0011), or `PromptedDecisions` on any language model.
                 Language models: `LLM_MODEL` at `LLM_EFFORT` (Verdicts, exports), `ANSWER_LLM_MODEL` at
                 `ANSWER_LLM_EFFORT` (chat, Panel and spoken answers), `LLM_FAST_MODEL` (spotting, keyterms,
                 queries). Decision models: `CLAIM_DECISION_MODEL`, `WEB_DECISION_MODEL`,
                 `SUBJECT_DECISION_MODEL`, `MODERATION_DECISION_MODEL`, `INJECTION_DECISION_MODEL`,
                 `ADDRESS_DECISION_MODEL`;
                 `InjectionScreen`, which flags text aimed at instructing CoCall (ADR 0016)
                 `RedactingModel`, `RedactingStreaming`, `RedactingDecisions`: every request leaves
                 with placeholders for identifiers and credentials (ADR 0017)
                 `tracing`: each request a Langfuse generation named by its `task`, recorded in
                 the adapters after redaction, when `LANGFUSE_*` keys are set (ADR 0023)
                 and `LangfuseTracer`, which `main` installs as `core.tracing`'s tracer
    privacy/     Identifiers and credentials kept from vendors (ADR 0017): `normalising` reads
                 text as written to hide them (spoken digits, other scripts, invisible
                 characters, spelt-out emails) and traces each match back; `detection` finds them
                 (Microsoft Presidio's recognizers on a regex tokenizer, detect-secrets' vendor
                 patterns, CoCall's UPI, bank-account, GSTIN, licence, birth-date, IP and
                 credential recognizers); `redaction` swaps them for numbered placeholders and
                 restores what a model wrote, however it wrote them, for the audience it is for;
                 `policy.POLICY`, versioned, says what each kind does at each destination, which
                 kinds each audience reads back, and how each check fails (ADR 0024); `egress` is
                 the independent last look at what leaves;
                 `queries.private_safe_query`, the one check every web query passes before it
                 leaves, for answers and the Verifier alike
    materials/   Meeting Materials: split per page/slide/sheet and sent to the Knowledge Base
                 behind its `KnowledgeBase` protocol, the Indexing state, Internal/Shareable,
                 `search` (the one way to passages, and the boundary for each Audience, leaving
                 out pages the injection screen flagged), keyterms from local text, the screen's
                 background pass over each Material, and the Trash (ADR 0010, ADR 0014, ADR 0016)
    aws/         The only AWS adapter: originals and split documents in S3, the Bedrock managed
                 Knowledge Base's Custom data source (ingest, status, delete, Retrieve), and each
                 Artifact Version's file in S3 (`S3ArtifactFiles`); `clients` builds every boto3 client
    tinyfish/    The only TinyFish adapter: Search and Fetch behind `core.web.WebSearch` (ADR 0012)
    ingest/      `MeetingIngest`: one meeting's realtime stream in (Sarvam audio or Recall transcripts,
                 per the transcription switch); chat relayed to Invocations. `Recorder.accept`, the
                 one way an Utterance (heard, or the Agent's spoken answer) reaches the Transcript:
                 code-mixed text, stored, pushed live, then checked. Background work is contained:
                 a failure is logged, never cancels the app's task group
    answers/     The Q&A engine: Transcript + passages retrieved for the audience in, an answer
                 with Citations out (`engine`); `prompts` is all the model is told, `gathered` what an
                 answer may rest on, `spoken` an answer streamed for the voice, `asks` the Panel's
                 kept conversations;
                 `answers.web` looks up public facts for answers (Web Lookups, privacy-checked
                 queries); `answers.guardrails` screens answers for the meeting (ADR 0016);
                 `answers.refusals` is the fixed refusal of an Artifact asked for in the meeting
    invocations/ `@CoCall` in meeting chat: detects Invocations, answers for the meeting audience,
                 posts the answer through `meetings`
    verifier/    The decision gates around spotting, Claim spotting (fast model), the Materials
                 Finding from retrieved passages and the web Finding from Trusted Sources (frontier
                 model), the guards that keep a Correction to a confident, verbatim-quoted
                 contradiction about the same thing as the Claim (decision call 3), the combined Verdict, storage, live and post-call passes
    voice/       Voice (ADR 0015): `service.Voice`, the one object the app wires and routes call
                 (`listen`, `serve_page`, `mute`, `is_muted`, `state`, `subscribe`, `play_test_tone`),
                 composing the parts below; `wake.addressed`, the Wake Phrase matcher (Latin and native
                 scripts, start of a sentence only); `addressing.AddressJudge`, which tells a name with
                 no pause after it that calls the Agent from one that only mentions it; `listening`, per meeting with voice on, turns
                 the pipeline's `SpeechHeard`/`SpeakingPaused` signals into `VoiceInvocation`s, and
                 hands every signal on (`overheard`) for interruptions
                 (and the Wake-Phrase-alone listening window); `page` is the Output Media page Recall's bot loads as the Agent's
                 camera and microphone (`assets/page.html`, one file, no meeting data) and
                 `VoicePages`, each meeting's one live page socket: PCM and control out, the
                 page's reports in; `floor`, who is speaking in each meeting, per listener (an ingest connection); `speakable`, the
                 streamed answer cut into sentences fit to be said (no Markdown, links, Wake
                 Phrase); `phrases`, the apology and other phrases kept ready as audio per
                 language; `interruptions`, the duck/pause/resume/stop state machine for whoever
                 speaks over the Agent, and the per-language backchannel and stop words;
                 `answering.VoiceAnswers`, each meeting's spoken answers (queue, mute, chat fallback);
                 `answer.Answer`, one of them from question to Transcript; `playback.Playback`, what
                 the page was sent of it and reports hearing;
                 `giving_way.GivingWay`, one answer's interruption carried out against the page
                 and the floor; muted by the Owner or a Delegate (kept in `meetings` across restarts)
    artifacts/   Artifacts (ADR 0019, ADR 0021): `Artifacts` admits a request (one in progress per meeting,
                 `ARTIFACTS_PER_HOUR` per person), keeps it with its Versions (`ArtifactRepository`),
                 writes it in the background through its own `ArtifactWriter` and `ArtifactFiles`
                 protocols, and publishes each status change on the feed;
                 `sources.SourceGatherer` gathers what was ticked into a `Writing`, from which three
                 peer drafters ask the Artifact model: `document_drafting.DocumentDrafter` for
                 `blocks.Block`s, `sheet_drafting.SheetDrafter` for a Spreadsheet (the requester's
                 Columns, formulas by column name checked in `formulas`; `cells` reads a cell as its
                 Column's value, so the drafter's notes and the workbook agree) and
                 `deck_drafting.DeckDrafter` for a Deck (slides in fixed `blocks.SlideLayout`s, falling
                 back to one their content suits); `drafting` holds the `Draft` they return and how
                 its text is tidied and checked, and `figures` flags Unsupported Figures.
                 `writer.DraftingWriter`, the `ArtifactWriter`, picks the drafter, renderer and file
                 extension of the Artifact's kind, with the meeting's name
                 (`core.meeting_lookups.MeetingName`, `MeetingRepository.name_of`): `docx`, `xlsx` or
                 `pptx` (laid out in the Deck's Theme read by `themes`: colours and fonts by
                 reference, contrast-checked; native charts, "(continued)" slides, notes, fades),
                 the three sharing `house_style` (byline, Sources, AI note, where figures are
                 highlighted). A Theme comes from `theme_library.DeckThemes` (a bundled Preset in
                 `deck_themes/`, or an Uploaded Theme read in the Materials sandbox and kept in
                 Postgres); a Deck's optional Outline is read by `outline.read_outline` in the same
                 sandbox (`materials.read_text_safely`); a Revision is the next Version, written
                 whole from the last Ready one (a drafter's `draft` with a `Revision`);
                 the Trash and purge follow ADR 0014
    export/      Meeting Transcription: cleaning with the model, the number guard, and the
                 PDF (bundled Noto fonts), DOCX and Markdown renderers sharing one layout
    api/         The HTTP and websocket surface, minus the routes themselves:
                 `deps` (request-scoped services, `Services.voice` among them, the `Authenticator` protocol and signed-in user,
                 `VisibleMeeting`, access-error mapping), `inputs` (the validated types every route
                 takes), `ingest` (the addresses Recall's bot reaches, ingest and voice page, and
                 redacting their tokens), `upload_limit` (every upload route's cap on size and on stalling, held
                 only while the body arrives)
      routes/    One module per route group, each exposing `router`: auth (`/api/me`),
                 meetings, transcript, export, materials, asks, chat, artifacts, deck_themes, verdicts, ingest,
                 voice. Routes stay thin: parse, ask a service, shape the view
  migrations/    Alembic; env.py reads `app.core.config`. Migrations don't get `Base`'s naming
                 convention: name every constraint and index in full, and drop it by that name
                 (`tests/test_migrations.py` runs every downgrade, and compares the columns with the rows)
  tests/         Mirrors `app/`, one package per module (tests/core, tests/api, ...)
frontend/        Next.js frontend (Tailwind v4, shadcn/ui on Radix); no src/ folder:
  app/           Routes (App Router pages and layout) only; each page renders one component
  components/    Screens and their parts, one folder per feature, named by the glossary:
                 shell/ (signed-in frame, brand, theme), common/ (shared by several features),
                 meetings/ (home: list, join, stats, trash), panel/ (the Companion Panel page,
                 its tabbed side panel and the cards in it, export, meeting settings),
                 transcript/, verdicts/ (Corrections and Citations), ask/, materials/,
                 artifacts/ (the Artifacts tab: list, New dialog, Revise), auth/;
                 ui/ is shadcn/ui, generated, not hand-edited
  hooks/         Client-side React hooks (`use*`): data loading, the live feed's parts, API errors
  lib/           Plain modules with no React: the API client (lib/api/, one module per resource
                 behind index.ts) and its schemas, the meeting's live feed (meetingFeed.ts), pure helpers
  test/          Test doubles shared by component tests (fake backend, fake websocket)
                 The frontend talks only to the backend API, through its /api rewrite
```

## Dependency direction

The main rules below are enforced by import-linter contracts in `backend/pyproject.toml` (`uv run lint-imports`, part of `./check.sh`); a new rule goes there too. `./check.sh` also imports the app with production dependencies alone, so nothing it needs can sit in the dev group.

`main` → `api`, `core` and every module it composes. Nothing imports `main`. `core` imports nothing from `app` except `core`; everything may import `core`. `privacy` → `core` only; `llm`, `materials` (keyterms), `answers` and `verifier` (web queries) use it.

`api.routes` → `api.deps`, `api.inputs` and the domain modules; nothing outside `main` imports `api.routes`.


`providers` → every vendor package and the protocols they satisfy. Only `main` imports it; nothing else imports `recall`, `sarvam`, `aws`, `tinyfish` or `clerk`, and those never import each other.

`api` → `core.identity`, `bridge`, `meetings`, `export`, `ingest`, `transcript` → `transcript.model`

`ingest` → `speech`, `transcript`, `bridge`, `core`. It reads the bridge's stream through `bridge.BridgeMessages`, which `recall.RecallMessages` satisfies. It is handed the Verifier's `check` and the Invocations' `answer_chat` as plain callables by `app.main`, so it imports neither.

`clerk` → `core` only. `api.deps.signed_in_user` asks the `Authenticator` in `Services` (`clerk.ClerkAuthenticator`, built in `app.providers` with its own `httpx.AsyncClient`; tests pass a fake through `create_app(settings, Overrides(authenticator=...))`) for the verified identity, then finds or makes the User by their Clerk user id through `accounts` (by email only for an account with no Clerk user, or whose Clerk user is gone). Signing in, up and out happens in Clerk on the frontend; the backend has no auth routes besides `/api/me` (the signed-in user as the backend sees them; the frontend takes identity from Clerk and doesn't call it). An identity is asked for again after a minute. While Clerk is unavailable the last answer counts for 5 minutes more; after that, or for someone not seen before, `identify` raises `IdentityUnavailableError`: 503 over HTTP, close 1013 on the live websocket.

`speech` → `transcript`. `sarvam.stt.SarvamPool` implements its `Recognition`; `sarvam.transliteration` implements `transcript.code_mixing.Transliterator`; `transcript` never imports `sarvam`.

`meetings` → `accounts.model`, `bridge`. `meetings` sends the Agent and asks after it through its own `MeetingBridge` protocol (`create_bot`, `bot_sent_for`, `bot_phase`, `leave`, `send_chat`). `recall.RecallClient` satisfies it directly: `app.providers` constructs it with the transcription setting and `app.main` passes it in, so `meetings` never imports `recall`. `recall` maps Recall's status codes to the neutral `bridge.BotPhase`, reported as a `bridge.BotStatus` with the time of the first status change into that phase. The bot's metadata carries the meeting's id, so `bot_sent_for` finds one whose creation went unanswered, and takes only a bot whose own metadata names the meeting. Recall's `sub_code` maps to `bridge.BotTrouble`, from which `meetings.failures` words the Meeting's `failure_reason`. `meetings.heard_through` is handed `MeetingIngest.hearing` by `app.main`, so neither imports the other.

- `transcript.model`, `speech.model` and `bridge` are the shared vocabulary. They depend on nothing but each other.
- `speech` and `recall` don't know about each other. `api` wires the pieces together: Recall audio comes in, is parsed into `AudioChunk`s by `recall`, transcribed into `Utterance`s by `speech`, and passed to an `UtteranceSink`.
- Each source of Utterances, whether the Sarvam pipeline or Recall's built-in transcription fallback, delivers to `ingest.Recorder.accept` (an `UtteranceSink`), the one place an Utterance is recorded; the Agent's spoken answers come through it too.
- `meetings` owns authorization (`Owner` and `Delegate`). Every frontend-facing route and websocket asks `meetings` before returning Transcript data (ADR 0002). The one check is `meetings.access.can_view`; routes reach it through `Meetings.visible_to` and `Meetings.get_for`, which answer 404 alike for missing and forbidden meetings. Every route under `/meetings/{meeting_id}` that reads or adds to a meeting takes `api.deps.VisibleMeeting`, and `tests/api/test_access.py` walks the app's routes so one that forgets fails. Owner-only operations (managing Delegates, deleting) also pass `meetings.access.can_manage`; a Delegate who fails it gets 403. `api.errors.meeting_not_found` and `owner_only`, registered in `main`, are the one mapping of those refusals to 404 and 403, and `meetings.access.role_of` gives the viewer's `Role`.

## Meeting lifetimes

`core.lifetimes.MeetingLifetimes` is the one place that knows, in this process, whether a meeting is live or over and whether the Agent's voice or chat answers are muted. `main` builds one and hands it to every service that keeps something per meeting. Each service registers that state itself, in its constructor, so `main` never lists who has something to forget:

- **Per-meeting dicts** go through `keep` and lose the meeting as soon as it is over: `VoiceListening`'s floors, `VoicePages`' tile states, `Moderation`'s sender flags, and the mutes themselves.
- **Wind-downs**, work that must happen when a call ends, subscribe with `when_over`. Today that is `VoiceAnswers` (stop the answer being spoken, release warm Bulbul streams) and, wired in `main` because it is a use case rather than state, the Verifier's post-call pass, started in the background.
- **Mutes**: `Meetings.mute` is the one way a mute changes: one at a time per meeting, it stores it (only while the meeting is active), sets it here (`Mute.VOICE`, `Mute.CHAT`) and, for the voice, tells `when_voice_muted` listeners (`Voice.mute`, which stops the answer being spoken). `Meetings.restore_mutes` does the same at startup.
- **Over**: The status poll and deletion can both report the same ending. `MeetingLifetimes.over` ignores duplicate endings while the meeting is remembered. The meeting reads as over first (`is_over` remembers the latest `REMEMBERED_OVER`, so a late question or page report warms no voice), then kept state goes, then every wind-down runs at once, each failure logged without stopping the others.

State that cleans up after itself stays out: the Verifier's per-meeting pass locks (counted, dropped when the last user leaves; a post-call pass holds one after the call is over), `ChatInvocations`' in-flight count, page sockets, and the live feed. `MeetingIngest` keeps when each meeting's connection was lost through `keep`. A new per-meeting dict that lives as long as the call goes through `keep`.

## Dependencies of the L2 and L3 modules

`materials` → `llm`, `core`, `transcript.model`; it talks to AWS only through its own `KnowledgeBase` protocol, which `aws.BedrockKnowledgeBase` satisfies (tests use an in-memory fake). `answers` → `llm`, `materials`, `transcript`, `bridge` (its chat limit), `core`; it searches the web through the `core.web.WebSearch` protocol, which `tinyfish.TinyFish` satisfies, so it never imports `verifier` or `tinyfish`; it reads through `TranscriptRepository` and `MeetingMaterials` themselves, so its tests use real rows. `invocations` → `answers`, `bridge`, `materials.model`; it posts through its own `MeetingChat` protocol, which `meetings.Meetings.post_in_chat` satisfies (through `MeetingBridge.send_chat`), so it never imports `meetings` or `recall`. `verifier` → `llm`, `materials`, `transcript`, `core`, `meetings.model` (`MeetingPhase`). Spotting, judging and keyterm picking are plain functions taking the `llm.Model` they use. `tinyfish` → `verifier` (its `WebSearch` types) and `core`. `meetings` asks `materials` and `artifacts` to withdraw, restore and erase what they keep of a meeting through its own `MeetingContents` protocol (`meetings.EveryContents` tells each in turn), and tells `core.lifetimes.MeetingLifetimes` that a call is over (see Meeting lifetimes); `MeetingMaterials.when_purged` likewise tells subscribers a meeting's Materials are purged; `materials.follow_indexing` tells it a Material is Ready through `on_ready`. `app.main` wires all three. None of them knows who may see a meeting: routes ask `meetings` first, as for the Transcript.

What an answer may see is decided by `materials.Audience` inside `MeetingMaterials.search`: `MEETING` (Invocations) gets only Materials Ready and Shareable (a Material mid-switch counts as Internal), `PANEL` (Asks, Verdicts) gets every Material indexed at least once. Only those Materials are asked for, with a `meeting_id`/`material_id`/`shareable` filter, and every returned passage is checked against them again, since AWS calls its filtering no security boundary. Internal passages never reach a meeting answer's prompt, so no prompt can extract them.

`artifacts` → `core`, `transcript`, `llm` (the `Model` it drafts with), `materials` (`search` and `Passage`). The service writes through its own `ArtifactWriter` protocol, which `writer.DraftingWriter` satisfies (tests pass fakes), and stores files through `ArtifactFiles`, which `aws.S3ArtifactFiles` satisfies, so it never imports `aws`.

`voice` → `speech.model`, `transcript.model`, `transcript.agent_name` (the name's renderings, shared with `speech`), `core`, `bridge` (its chat limit). It reaches the answer engine, Bulbul, chat and `Recorder.accept` through its own protocols (`SpokenAnswers`, `Synthesis`, `MeetingChat`, `Record`), which `answers.Answers`, `sarvam.tts.TtsPool`, `meetings.Meetings` and `ingest.Recorder` satisfy, so it imports none of them. `speech` tells a meeting's `SpeechListener` (given per meeting by `Voice.listen`, which `app.main` passes to `SpeechPipeline`; none when voice is off) what it hears, and tells it `lost(participant)` when that speaker's transcription fails, so `speech` never imports `voice`. It never imports `meetings`, `recall` or `api`: the page routes ask `meetings` for the meeting behind a voice token, and `app.main` wires the rest.

`export` → `llm`, `transcript.model`. `llm` is the only module that imports the OpenAI SDK, in `openai_compatible`. For spoken answers it also streams plain text (`stream`, `llm.StreamingModel`), turning a cut-off, filtered or broken stream into `ModelError`. Otherwise it asks for strict JSON-schema structured output with `chat.completions.parse`, (with OpenRouter, routing only to providers that honour it; or, with `LLM_STRUCTURED_OUTPUT=json_object`, asks for the schema in the prompt), and turns refusals, cut-off answers, schema mismatches and API errors into `ModelError`. It passes the key and base URL explicitly so ambient `OPENAI_*` variables are never used. It and `openrouter_decisions` trace each request to Langfuse when configured (ADR 0023); only `llm` imports the Langfuse SDK.

## Runtime flows

How a request or an event travels, one file per area. Read the one for what you are changing, and update it with the change:

- Joining a meeting, bot status, ingest, speech recognition, the live Transcript, exports: `flows/meeting.md`
- Uploading, indexing, searching and trashing Materials: `flows/materials.md`
- Asks in the Panel and Invocations in meeting chat: `flows/answers.md`
- Checking Claims and posting Corrections: `flows/verifier.md`
- Wake Phrase, spoken answers, interruptions and mute: `flows/voice.md`
- Drafting, revising and downloading Artifacts: `flows/artifacts.md`
- Guardrails and redaction on every model request: `flows/guardrails.md`

## Configuration and validation

- Only `core.config.Settings` reads the backend's environment: the backend variables in `.env.example` (the file also lists the few the frontend and `./dev.sh` read, marked as such), each validated at startup (URL schemes, ranges, enums). Outside development, every service key must be set and both base URLs must be https, or the app refuses to start, and `/docs`, `/redoc` and `/openapi.json` aren't served.
- Tuning (speech detection, Sarvam pacing and timeouts, ingest buffers, model timeouts, Verifier and answer limits, upload caps other than the plan's upload size) is not configuration: each module owns its knobs as the defaults of one frozen dataclass (`DetectionTiming`, `StreamTiming`, `TtsTiming`, `SpeakerLimits`, `IngestLimits`, `VerifierLimits`, `WebLimits`, `AnswerLimits`, `LookupLimits`, `InvocationLimits`, `MaterialLimits`, `VoiceTiming`, `AnswerTiming`, `InterruptionTiming`) or a module constant, and is retuned by editing code; tests pass their own values. Cross-field rules (a sentence pause shorter than a turn pause, pieces shorter than Sarvam's limit) are checked in each dataclass's `__post_init__`. Settings keeps only what differs by deployment or plan: keys, URLs, models, the voice catalogue, Sarvam's stream concurrency, TinyFish quotas, rate limits per minute and the upload size.
- Vendor URLs and protocol facts (Sarvam's sample rate, VAD frame size, export batch sizes) stay private constants of the one module that owns them.
- Every outbound call is bounded: model calls, AWS, TinyFish and transliteration each have a timeout (and retries where safe) as a constant in their adapter. Rate limits, live hubs, voice state and the agent poller live in this process; several backend processes would split them, so a second one refuses to start (`core.db.the_only_backend`, a Postgres advisory lock taken in the lifespan; `DATABASE_URL` must be a direct, not pooled, connection). They move to a shared store before scaling out. `./serve.sh` starts the backend in production: migrations, then uvicorn with one worker and `--ws-max-size 1048576` (no websocket message CoCall accepts, from Recall's audio to the voice page's reports and the Panel's, comes near 1 MB; uvicorn's default is 16 MB). It refuses to run when the settings say `APP_ENV=development`; locally, `./dev.sh` passes the same limit.
- Every inbound payload is parsed by a pydantic model at its boundary: frontend requests (`api.inputs`), Recall realtime messages (`recall`), Sarvam messages and answers (`sarvam`), Clerk's keys and users (`clerk`), model and decision answers (`llm`) and TinyFish results (`tinyfish`); AWS responses are typed by the boto3 stubs (`aws`). Language tags from any source go through `transcript.model.language_tag`.
- The live Transcript websocket refuses any `Origin` other than `FRONTEND_BASE_URL`. Ingest tokens are redacted from server logs.
- Every error the user can see is a plain sentence saying what went wrong and what to do, never a library's message, field path or stack trace; what actually failed is logged. The backend always answers errors as `{"detail": "..."}`: `api.errors` rewords FastAPI's validation errors and answers anything unhandled with a generic 500, and upload refusals are worded in `materials.errors`. The frontend shows `detail` as is; `lib/api/http.ts` `messageOf` gives a plain sentence for an unreachable backend, a reply without a readable reason or of the wrong shape, and sends anything else to the console rather than the screen.

The hub is per process. Running more than one backend process would need a shared broker in its place.

## Logging

Every time a person reads (the frontend, exports, the times the answering model sees, log lines) is India Standard Time as `%d-%b-%Y %I:%M:%S %p` (a meeting's own start and end, in the frontend, to the minute and with the date once: "24-Dec-2026, 2:27 PM – 2:32 PM"), through `core.ist.format_ist` in the backend and `lib/time.ts` in the frontend; times are stored and sent over the API as UTC.

`core.logs.configure_logging`, called once by `main.serve`, sends the backend's logs to a single file, `LOG_FILE` (default `logs/backend.log`; a relative path is from the repository root wherever the backend starts, so it sits in `logs/` beside `./dev.sh`'s `frontend.log` and `ngrok.log`; uvicorn's console handlers are removed so nothing is written twice, and `backend/uvicorn-log.json` gives the dev reloader's own lines the same shape), through one `RotatingFileHandler` (10 MB, 5 backups). Each area of the codebase (`api`, `clerk`, `meetings`, `transcript`, `materials` with `aws`, `answers`, `verifier` with `tinyfish`, `speech`, `recall`, `voice`, `export`, `llm` with `privacy`, `artifacts`, `core`, `server` for uvicorn) has its own handler on its loggers, which labels the entry with the area and writes it through that one rotating handler; libraries' warnings go through `other`. One rotating handler, because several rotating the same file would rename it under each other. Every entry is time, level, area and message; uvicorn's request lines drop the client address (always the local frontend's proxy):

```text
20-Nov-2026 07:14:19 PM | INFO     | meetings   | Agent joined
20-Nov-2026 07:14:20 PM | INFO     | server     | GET /api/meetings/8c41… 200
```

Modules log through `logging.getLogger(__name__)` and never add handlers themselves; a new top-level module gets an area in `core.logs.AREAS`. Tests build the app with `create_app`, which leaves logging alone.
