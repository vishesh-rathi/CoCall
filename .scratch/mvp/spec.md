# CoCall MVP Spec

Status: ready-for-human

Vocabulary follows [GLOSSARY.md](../../GLOSSARY.md). Decisions behind this spec are in [docs/adr/](../../docs/adr/).

## Goal

A solo-built personal project: an Agent that joins Google Meet, Zoom and Teams calls for sellers on sales and client calls. It keeps an accurate Transcript in English, Hinglish and Indic languages, answers Invocations, privately checks Claims against Meeting Materials and trusted web sources, and produces Artifacts. If it holds up on real calls, it gets productized.

Launch persona: the seller's side of a sales or client call. Hinglish and Indic accuracy is a strength within that persona, not a separate wedge.

## Interaction contract

- The Agent speaks or posts in the meeting **only** in response to an Invocation. It never interrupts and never corrects anyone publicly.
- On joining, the Agent always posts a **Disclosure Notice** in meeting chat, for example "CoCall is transcribing this meeting for {Owner name}". Its camera tile shows "Transcribing". Neither can be turned off.
- **Any participant** may invoke the Agent, in chat with `@CoCall` or aloud with the **Wake Phrase** ("Hey CoCall" or "CoCall," at the start of a sentence). Answers given in the meeting, written or spoken, draw only on the Transcript and **Shareable Materials** for anything about the call, the companies or the deal. Internal Materials, Corrections and Verdicts are never revealed in the meeting. Spoken, the Agent takes part like a colleague on the host's team: it also gives views, recaps and general knowledge, but never commits the team to anything (ADR 0015).
- **Voice** is an Owner switch per meeting, on by default. When it is on, the Disclosure Notice also says how to ask aloud. The Agent speaks only when someone has said the Wake Phrase, waits for a free floor before it starts, and gives way to anyone who interrupts it. The Owner or a Delegate can mute it from the Panel at any time (ADR 0015).
- **Corrections, Asks, Artifacts and Transcript export** are available only to the **Owner and Delegates**, and only in the **Companion Panel** (ADR 0003). Platform host roles grant nothing (ADR 0002).
- An Invocation asking for an Artifact, in chat or aloud and from anyone, is refused upfront with a short reason ("Sorry, I can't make documents, decks or spreadsheets from the meeting. Only {Owner}'s team can request those, from their CoCall panel."). Nothing is generated (ADR 0019).

## Architecture

```text
Meet / Zoom / Teams
      │
   Recall.ai bot ── raw audio per participant (one websocket, 16 kHz PCM) ──┐
      │  chat in/out, Disclosure Notice                                     │
      │  Output Media webpage (L4 voice: plays the PCM the backend streams)  │
      ▼                                                                     ▼
 CoCall backend (Python / FastAPI)                     Speech pipeline (ADR 0005)
   ├─ Meetings, Owners, Delegates                        speech detection per participant
   ├─ Transcript store (Neon Postgres, ADR 0013) ◄─────  → Sarvam saaras:v4 connection pool
   ├─ Meeting Materials → S3 + Bedrock managed Knowledge Base, ap-south-1 (ADR 0010)
   ├─ Decision call 1 → Claim spotter (cheap model) → Decision call 2 (ADR 0011)
   │     → Findings: Materials retrieval ∥ web via TinyFish (ADR 0012) → Verdict judge (frontier model)
   ├─ Q&A engine (chat and voice Invocations + Ask, over retrieved passages) and Artifact generator (frontier model)
   ├─ Voice (ADR 0015): Wake Phrase in the Sarvam text → spoken answer → Sarvam bulbul:v4-flash → Output Media page; Interruptions from per-participant speech
   └─ Websocket push ──► Companion Panel (Next.js)
```

- **Transcript**: stored as spoken, with speaker names, timestamps and normalized numbers. It is the single shared context (ADR 0004). Timestamps come from Recall's packets.
- **Speech-to-text**: Sarvam `saaras:v4` in transcribe mode (native script; its code-mixed twin comes from Sarvam transliteration) with automatic language detection and keyterms (at most 50) drawn from Meeting Materials. Only speech is streamed, which keeps cost close to meeting length. Recall's built-in transcription is kept behind a switch as a debugging fallback.
- **Models**: all called through one model interface on OpenRouter (ADR 0008), with schema-validated structured answers, so switching model is a config change (`LLM_MODEL`).
  - Claim gating and web routing: two decision-model calls (ADR 0011), Liquid d1.3-ultra for call 1 (threshold 0.2) and Gemini Decision 2 for call 2 (Web-eligible at 0.9, re-measured after the move from Decision 1), both through OpenRouter's decisions endpoint (ticket 25).
  - Claim spotting: a cheap, fast model, run only on Utterances the first decision call passes.
  - Verdicts, Q&A, Asks and Artifacts: a frontier model such as Claude Sonnet 5.5, given retrieved passages, never whole Materials. Artifacts use a model with a 1M-token context, so the whole Transcript is always sent.
- **Meeting Materials**: uploaded by the Owner or Delegates only, through the Panel. Accepted formats are PDF, DOCX, PPTX, XLSX/CSV, TXT and Markdown. Every upload is Internal by default. The original goes to S3 and a Bedrock managed Knowledge Base in `ap-south-1`, split per page (PDF, and PPTX converted to PDF) or per sheet so Citations name a location. A Material is Indexing until searchable. Every Ask, answer and Verdict retrieves passages through one filter on `meeting_id` and, for the meeting audience, `shareable` (ADR 0010).
- **Web verification**: only Web-eligible Claims are searched, through TinyFish, as a query for the fact with no participant or client names. Evidence comes only from Trusted Sources, quoted from the fetched page (ADR 0012). The Owner can turn web checks off per meeting.
- **Citations**: every Finding shows its evidence in the Panel: the Material's name, page, slide or sheet and the retrieved passage, or the web URL, title, quote and the page's date.
- **Voice** (ADR 0015): with voice on, the bot is Recall's `web_4_core` variant ($0.10 per bot-hour on top of the $0.50), and its camera is our Output Media page, which draws the "Transcribing" tile and plays what the backend streams. The Wake Phrase is found in the Sarvam text of each participant's speech, cut at short pauses so it is seen quickly. The answer uses the same meeting-audience boundary as chat. It is streamed as plain text in the asker's language and script, synthesised sentence by sentence by `bulbul:v4-flash` (16 kHz `linear16`, one voice per language), and recorded in the Transcript as the Agent's Utterance, holding only what was actually heard. The Agent never speaks over anyone. A short backchannel ("haan", "hmm") pauses it and it resumes. Real speech stops it for good.
- **Artifacts** (ADR 0019): requested from the Artifacts tab of the meeting page's side panel (New: type, what it should be, length Short / Standard / Detailed as up to 1 / 3 / 6 pages, sources: Transcript so far, Shareable Materials, Internal Materials off by default). One in progress per meeting and 5 an hour per person. An in-process job asks the model for schema-validated blocks over the whole Transcript and up to 30 retrieved passages, flags Unsupported Figures, and renders the file. Revisions add immutable Versions (at most 10). Files go to S3 in `ap-south-1`, rows to Postgres; Artifacts follow meeting deletion and the Trash. English only for now.
- **Retention**: everything stays in the Owner's account until the Owner deletes it. Deleting a meeting or Material removes it from every answer at once, keeps it in the Trash for 7 days, then purges it; "Delete permanently" skips the Trash (ADR 0014).

## Layers and finish lines

Each layer must pass its finish line before the next one starts.

| Layer | Scope | Finish line |
| :-- | :-- | :-- |
| **L1 Transcript** | Owner sign-in; join by link from the Panel; Disclosure Notice; speech pipeline; live Transcript in the Panel; Meeting Transcription export (PDF, DOCX, Markdown; native, code-mixed or both transcripts; optional English translation); Delegates; delete meeting | On 5 of your own real calls, at least one in Hinglish, every Utterance has the right speaker, and the exported Meeting Transcription can be followed without the recording. |
| **L2 Chat Q&A** | Upload Meeting Materials to the Knowledge Base (Indexing state) and mark them Internal or Shareable; keyterms taken from Materials; `@CoCall` chat Invocation; Ask box in the Panel; answers cite retrieved passages | Questions about the call or Shareable Materials are answered correctly within about 5 s. Deliberate probing never reveals Internal Material. |
| **L3a Verifier: Materials** | Decision-model gate, Claim spotting, Findings and Verdicts against Materials with Citations, Corrections in the Panel, a ✓ next to Supported Claims; live checks for Claims with a number, date or named thing, the rest in a post-call pass | On a scripted call with 10 planted errors and 20 true or opinion statements: at least 7 caught and **0 false Corrections**. |
| **L3b Verifier: Web** | Web-eligible routing, TinyFish search and fetch, Trusted Source Findings with Citations, Conflicting Sources with disclaimer, per-meeting web switch | On a scripted call with 10 planted general-fact errors: at least 7 caught, **0 false Corrections**, and no confidential Claim ever sent to the web. |
| **L4 Voice** | Wake Phrase in any supported language; spoken answers from the meeting audience's context (Sarvam `bulbul:v4-flash`, in the asker's language); waiting for a free floor; pausing for backchannels and stopping for Interruptions; the Agent's spoken answers in the Transcript; voice switch and mute in the Panel; through our own Recall Output Media page (ADR 0015) | On real calls from India: speech starts within about 1.5 s of the question ending (median); the Agent goes quiet within about 300 ms of being interrupted; no false wake in an hour of talk that mentions CoCall; answers in Hindi, Hinglish, English and at least two other Indic languages are judged natural by a native speaker; deliberate probing by voice never reveals Internal Material. |
| **L5 Artifacts** | Create Artifact card and job; documents (DOCX) with Unsupported Figures flagged, a Sources section and the AI note; Revisions as Versions; in-meeting requests refused; Artifacts in the Trash. Then XLSX, then PPTX, then an output-language choice (tickets 46–48) | On 3 of your own real calls, at least one in Hinglish, a follow-up recap and a proposal from each: 5 of the 6 need only light edits before sending, every figure not in a source is flagged, and with Internal Materials unticked a fact planted only in an Internal Material never appears. |

## Out of scope for the MVP

Co-interviewer mode; calendar auto-join; Zoom DMs; raise-hand (unsupported by Recall); a self-built RAG pipeline; a second speech-to-text or text-to-speech provider (Deepgram or Cartesia); native Google Docs, Sheets or Slides; uploads by participants other than the Owner and Delegates; choosing a hosting region (measured at L4, ticket 37); Pipecat or any hosted voice-agent framework (ADR 0015).

## Open facts to check

- ~~Sarvam's concurrent websocket limit~~: resolved. 20 concurrent on Pay as you go, plus a limit on how fast connections are opened (see issue 01).
- ~~Recall charge for raw audio per participant~~: resolved. Included in the $0.50 bot-hour (see issue 01).
- Whether streamed silence counts toward Sarvam's billed audio duration. The docs don't say, so it needs a live call with your Sarvam key. That's the silence test in issue 03.
- ~~Recall `is_host` and co-hosts~~: undocumented. Closed as unnecessary under ADR 0002.
- Real voice latency from India through Recall's Tokyo region. A network check from India reached Recall's edge in about 26–47 ms, which is only a proxy. End-to-end latency is measured at L4 (see issue 01).
- **New:** Recall keeps recordings indefinitely by default on this account. Bots must set `retention: null` (issue 02).
- **New (2026-12-01):** a one-day trial ingest into the Bedrock managed Knowledge Base (a table-heavy PDF, a chart-heavy deck, a multi-sheet spreadsheet, Hinglish text): what `Retrieve` returns for tables, sheet rows and figures, how long until `INDEXED`, and which chunk size to fix for good (ADR 0010).
- ~~Which decision model for each gate~~: settled in ticket 25. Call 1 uses Liquid d1.3-ultra (threshold 0.2) and call 2 uses Gemini Decision 2 (Web-eligible at 0.9; it replaced Decision 1 on 2026-12-18 after a re-score). Sarvam Prism works on pay-as-you-go without Provisioned Throughput, but missed the most Claims and hit 429s at 6 concurrent requests, so it is dropped.
- **New (2026-12-02, L4):** whether Sarvam Bulbul's websocket has a concurrency cap on Pay as you go. Only the 150-per-minute opening rate is published, so check the dashboard. Whether cutting speech at short pauses for the Wake Phrase lowers Transcript accuracy (ticket 33). Whether a participant's echo of the Agent's voice ever reaches the separate audio streams (ticket 37). Which hosting region gives the lowest India→backend→Tokyo latency (ticket 37).
- **New:** before any paying customer, a TinyFish agreement excluding training on our queries, or another search provider (ADR 0012).
