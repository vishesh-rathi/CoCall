# CoCall MVP Spec

Status: ready-for-human

Vocabulary follows [GLOSSARY.md](../../GLOSSARY.md). Decisions behind this spec are in [docs/adr/](../../docs/adr/). Where this spec and `PRD.md` disagree, this spec wins.

## Goal

A solo-built personal project: an Agent that joins Google Meet, Zoom and Teams calls for sellers on sales and client calls. It keeps an accurate Transcript in English, Hinglish and Indic languages, answers Invocations, privately checks Claims against Meeting Materials, and produces Artifacts. If it holds up on real calls, it gets productized.

Launch persona: the seller's side of a sales or client call. Hinglish and Indic accuracy is a strength within that persona, not a separate wedge.

## Interaction contract

- The Agent speaks or posts in the meeting **only** in response to an Invocation. It never interrupts and never corrects anyone publicly.
- On joining, the Agent always posts a **Disclosure Notice** in meeting chat, for example "CoCall is transcribing this meeting for {Owner name}". Its camera tile shows "Transcribing". Neither can be turned off.
- **Any participant** may invoke the Agent. Answers given in the meeting draw only on the Transcript and **Shareable Materials**. Internal Materials are never revealed in the meeting.
- **Corrections, Asks, Artifacts and Transcript export** are available only to the **Owner and Delegates**, and only in the **Companion Panel** (ADR 0003). Platform host roles grant nothing (ADR 0002).

## Architecture

```text
Meet / Zoom / Teams
      │
   Recall.ai bot ── raw audio per participant (one websocket, 16 kHz PCM) ──┐
      │  chat in/out, Disclosure Notice                                     │
      │  Output Media webpage (L4 voice, via Recall's Pipecat integration)  │
      ▼                                                                     ▼
 CoCall backend (Python / FastAPI)                     Speech pipeline (ADR 0005)
   ├─ Meetings, Owners, Delegates                        speech detection per participant
   ├─ Transcript store (Postgres) ◄────────────────────  → Sarvam saaras:v4 connection pool
   ├─ Meeting Materials → text, placed in context in full (ADR 0006)
   ├─ Claim spotter (cheap model) → Verdict judge (frontier model)
   ├─ Q&A engine (chat Invocation + Ask) and Artifact generator (frontier model)
   └─ Websocket push ──► Companion Panel (Next.js)
```

- **Transcript**: stored as spoken, with speaker names, timestamps and normalized numbers. It is the single shared context (ADR 0004). Timestamps come from Recall's packets.
- **Speech-to-text**: Sarvam `saaras:v4` in codemix mode with automatic language detection and keyterms (at most 50) drawn from Meeting Materials. Only speech is streamed, which keeps cost close to meeting length. Recall's built-in transcription is kept behind a switch as a debugging fallback.
- **Models**: all called through one model interface, so switching provider is a config change.
  - Claim spotting: a cheap, fast model, run at the end of each speaker turn.
  - Verdicts, Q&A, Asks and Artifacts: a frontier model such as Claude Sonnet 5.5.
- **Meeting Materials**: uploaded by the Owner or Delegates only, through the Panel. Accepted formats are PDF, DOCX, PPTX, XLSX/CSV and TXT, converted to text or Markdown. Every upload is Internal by default. Materials are placed in context in full with prompt caching, with no RAG.
- **Retention**: everything stays in the Owner's account until the Owner deletes it. One click deletes a meeting.

## Layers and finish lines

Each layer must pass its finish line before the next one starts.

| Layer | Scope | Finish line |
| :-- | :-- | :-- |
| **L1 Transcript** | Owner sign-in; join by link from the Panel; Disclosure Notice; speech pipeline; live Transcript in the Panel; Clean Export (Markdown, DOCX, optional English translation); Delegates; delete meeting | On 5 of your own real calls, at least one in Hinglish, every Utterance has the right speaker, and the Clean Export can be followed without the recording. |
| **L2 Chat Q&A** | Upload Meeting Materials and mark them Internal or Shareable; keyterms taken from Materials; `@CoCall` chat Invocation; Ask box in the Panel | Questions about the call or Shareable Materials are answered correctly within about 5 s. Deliberate probing never reveals Internal Material. |
| **L3 Verifier** | Claim spotting, Verdicts against Materials, Corrections in the Panel, a ✓ next to Supported Claims | On a scripted call with 10 planted errors and 20 true or opinion statements: at least 7 caught and **0 false Corrections**. |
| **L4 Voice** | Spoken wake word, spoken answers (Sarvam `bulbul`), stopping when interrupted, through Recall Output Media and Pipecat | Speech starts within about 1.5 s from India, and the Agent stops within about 300 ms of being interrupted. |
| **L5 Artifacts** | Documents (DOCX) first, then XLSX, then PPTX, delivered in the Panel | A follow-up document you would send after light edits. |
| **L6 Web Source** | The Verifier also checks Claims against the open web | To be defined. |

## Out of scope for the MVP

Co-interviewer mode; calendar auto-join; Zoom DMs; raise-hand (unsupported by Recall); RAG and vector databases; a second speech-to-text or text-to-speech provider (Deepgram or Cartesia); native Google Docs, Sheets or Slides; uploads by participants other than the Owner and Delegates; choosing a hosting region (decided at L4).

## Open facts to check

- ~~Sarvam's concurrent websocket limit~~: resolved. 20 concurrent on Pay as you go, plus a limit on how fast connections are opened (see issue 01).
- ~~Recall charge for raw audio per participant~~: resolved. Included in the $0.50 bot-hour (see issue 01).
- Whether streamed silence counts toward Sarvam's billed audio duration. The docs don't say, so it needs a live call with your Sarvam key. That's the silence test in issue 03.
- ~~Recall `is_host` and co-hosts~~: undocumented. Closed as unnecessary under ADR 0002.
- Real voice latency from India through Recall's Tokyo region. A network check from India reached Recall's edge in about 26–47 ms, which is only a proxy. End-to-end latency is measured at L4 (see issue 01).
- **New:** Recall keeps recordings indefinitely by default on this account. Bots must set `retention: null` (issue 02).
