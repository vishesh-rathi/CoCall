# Project Specification: Cross-Platform AI Voice & Multi-Agent Meeting Participant

> **Document Purpose:** High-signal technical and product context handoff summarizing locked design decisions, system architecture, API routing, market positioning, and MVP milestones for downstream engineering or AI-assisted reasoning.

---

## 1. Executive Summary

* **Concept:** A platform-agnostic AI agent that joins live group calls (Google Meet, Zoom, Microsoft Teams) as a participant. Unlike document-only tools (e.g., Claude Meetings), it combines **on-demand voice participation**, **silent background fact-checking**, **live web/internal knowledge search**, **speaker-diarized clean transcripts**, and **real-time artifact generation** (documents, slides, spreadsheets).
* **Core Differentiator:** Decoupled from single-vendor ecosystems (no mandatory Enterprise Claude/Copilot lock-in), natively cross-platform, MCP/BYO-knowledge friendly, and engineered for **multilingual and code-mixed speech** (e.g., Hinglish and regional Indic languages alongside global English).

---

## 2. Locked Interaction & UX Model

To maximize human trust, avoid social friction in multi-party calls, and minimize wasted voice inference costs, the agent follows a **Passive Voice / Silent Signal** interaction contract:

| Modality | Behavior Policy | Trigger / Mechanism |
| :--- | :--- | :--- |
| **Voice Output** | **Strictly passive by default** (never interrupts spoken conversation uninvited) | **Dual explicit invocation (both supported):**<br>1. **Spoken wake word** (e.g., *"Hey [Agent]"*)<br>2. **Manual trigger** (`@mention` in meeting chat, host UI button, or direct call-out) |
| **Proactive Fact-Checking & Blind-Spot Alerts** | **Silent, non-intrusive signaling** (preserves human control over airtime) | 1. Posts a concise, cited verification card in meeting chat.<br>2. Optionally triggers the platform's **Raise Hand** action or updates a subtle badge on the agent's video tile so a human can invite it to speak. |
| **Interruption Handling** | **Immediate barge-in yield** | Stops audio output immediately on human speech onset (`vad.speech_start` / early partial transcript) with echo cancellation enabled. |
| **Latency Masking** | **Instant acknowledgment** | For slow tool calls (2 to 4 s web/RAG lookups), outputs a brief spoken filler (*"Checking that now..."*) or drops a detailed link in chat while delivering a 1-sentence spoken answer. |

---

## 3. System Architecture: 3-Loop Multi-Agent Design

A single monolithic LLM cannot simultaneously sustain sub-second voice turn-taking, asynchronous claim verification, and structured document authoring. The system splits into an ingestion/routing layer feeding **three concurrent loops**:

```text
[Zoom / Meet / Teams]
         │ (WebRTC: Per-speaker audio tracks + chat events)
         ▼
[Meeting Bot Bridge]  ◄──── Recall.ai (Output Media) / MeetStream.ai
         │
         ▼
[Always-On Ear & Router] ◄─ Streaming STT + Cheap Classifier + Wake-Word / Manual Trigger Gate
   ├──► Loop A: Fast Voice Agent        (Sub-second spoken Q&A + live web/MCP tools)
   ├──► Loop B: Background Verifier     (Rolling 30-60s claim extraction + web/RAG check -> chat/raise-hand)
   └──► Loop C: Artifact & Transcript   (Diarized cleanup + live/post-call docs, slides, sheets)
```

### Component Breakdown
1. **Meeting Bot Bridge (Solved Infrastructure):**
   * Use **Recall.ai** (Output Media + per-participant audio/chat APIs) or **MeetStream.ai** (WebSocket voice-agent bridge) rather than maintaining custom headless browser bots.
   * **Diarization Strategy:** Capture **per-participant audio tracks** (or active-speaker metadata) from the bridge so utterances carry exact speaker attribution at the source before entering LLM context (`[Speaker Name]: "..."`), avoiding brittle acoustic clustering during overlapping speech.
2. **Always-On Ear & Cost-Control Router:**
   * Runs continuous low-cost streaming STT paired with a lightweight triage model.
   * Prevents burning Speech-to-Speech (S2S) or frontier LLM tokens during casual human banter. Only activates Loop A on explicit wake-word or manual invocation.
3. **Loop A — Fast Voice Participant:**
   * Orchestrated via **LiveKit** (WebRTC, echo cancellation, multi-participant state) or **Pipecat** (flexible Python pipeline).
   * Target latency: ~300 ms (native S2S) or ~600 to 900 ms (STT-to-LLM-to-TTS cascade).
   * Connected to real-time search (Tavily / Exa / Perplexity) and external tools via MCP.
4. **Loop B — Background Fact-Checker & Contradiction Detector:**
   * Consumes a rolling 30 to 60 s transcript window asynchronously.
   * Pipeline: `Filter verifiable claims (ignore opinions/hypotheticals) -> Cross-check against web search, attached decks, or company RAG/MCP -> Score confidence -> Emit silent chat citation / raised hand`.
5. **Loop C — Artifact & Polished Transcript Engine:**
   * Runs post-utterance formatting (filler removal, number/currency normalization, jargon correction) to build human-readable transcripts.
   * Generates shareable docs, slide decks, spreadsheets, or tickets on spoken/chat command or automatically at call end, posting links directly into the meeting chat.

---

## 4. Composable API Stack & Sarvam AI Utilization

Rather than locking to a single vendor, route dynamically by **meeting language profile** and **task complexity**.

### Recommended Provider Matrix

| Layer | Indian / Code-Mixed Calls | Global / English-Only Calls | Role & Rationale |
| :--- | :--- | :--- | :--- |
| **Meeting Bridge** | Recall.ai / MeetStream.ai | Recall.ai / MeetStream.ai | Cross-platform join, lobby handling, chat I/O, per-speaker audio. |
| **Orchestration** | LiveKit / Pipecat | LiveKit / Pipecat | Real-time media pipeline, turn management, tool execution. |
| **Streaming STT** | **Sarvam `saaras:v4`** | **Deepgram** (Nova) | Sarvam leads on 22 Indic languages + Hinglish/code-mixing; Deepgram leads on global English. |
| **Real-Time TTS** | **Sarvam `bulbul:v4-flash`** | **Cartesia Sonic** / **Gradium** / **Aura-2** | Sub-250 ms TTFA on Indic/Indian-English voices with Bulbul; low-latency natural English prosody globally. |
| **Triage & Fast Chat** | **Sarvam 105B** / Fast Open-Weight | **Gemini Flash** / **GPT-4o-mini** | Low-cost claim filtering, wake-word verification, quick spoken replies. |
| **Deep Reasoning & Artifacts** | Frontier LLM (Claude / Gemini Pro / GPT) | Frontier LLM (Claude / Gemini Pro / GPT) | High-accuracy contradiction reasoning, slides, spreadsheets, structured docs. |
| **Live Web Search** | Tavily / Exa / Perplexity Search API | Tavily / Exa / Perplexity Search API | Sub-second, pre-chunked, citation-ready snippets without raw HTML scraping. |

### Specific Sarvam AI Implementation Patterns
* **Official SDK Integrations:** Plug directly via `livekit-agents[sarvam]`, `pipecat-ai[daily,sarvam]`, and `langchain-sarvam`.
* **Dynamic Context & Jargon (`saaras:v4`):**
  * Set `language_code="auto"` and `stream_type="fast"`.
  * Scrape calendar invites, attendee names, and pre-read docs to inject up to **50 custom `keyterms`** at session start, and push mid-call updates via `config.update` without dropping the WebSocket.
  * For shared-mic edge cases or noisy rooms, tune server VAD (`silence_duration_ms`, `threshold`) or set `endpointing="manual"` driven by per-speaker bridge events.
* **Cross-Language Fact-Checking Trick:** Run `saaras:v4` with `mode="translate"` (or parallel English normalization) when participants speak Indic languages so Loop B extracts claims and queries web search in clean English for higher retrieval precision.
* **Readable Transcripts & Multilingual Exports:**
  * Use `mode="codemix"` or `mode="transcribe"` (auto-formats currency/numbers cleanly) instead of `verbatim`.
  * Optionally run **Sarvam Batch API with Diarization** post-call (handles up to 1-hour audio, word-level timestamps) for archival cleanup on single-mic conference rooms.
  * Use **Sarvam Document Intelligence** (pre-call PDF/brochure ingestion) and **Document Translation API** (exporting final summaries/proposals into regional languages).
* **Critical Tuning Details:**
  * **LiveKit + Sarvam Gotcha:** Explicitly pass `vad=None`, `turn_detection="stt"`, and endpointing `min_delay=0.07` (~70 ms) inside `AgentSession` to prevent LiveKit's bundled Silero VAD from conflicting with Sarvam's STT turn signals.
  * **Pipecat TTS Speed:** Lower `min_buffer_size` (e.g., from 50 to ~20 chars) on `bulbul:v4-flash` to minimize time-to-first-audio.

### Indicative Unit Economics (60-Minute Indian/Hinglish Meeting, ~5 Min Agent Speech)
* **Sarvam Streaming STT (`saaras:v4`):** $60 \text{ min} \times \text{INR } 0.49/\text{min} \approx \text{INR } 29.40$
* **Sarvam TTS (`bulbul:v4-flash`, ~4,000 chars):** $\approx \text{INR } 4\text{ to }8$
* **Sarvam 105B Triage (with context caching):** $\approx \text{INR } 1\text{ to }3$
* **Total Sarvam AI Speech/Triage Layer:** **~INR 35 to 40/hr (~USD 0.40 to 0.48/hr)** plus meeting-bot bridge cost (~USD 0.50/hr on Recall.ai) and variable frontier LLM calls for artifacts. Significantly cheaper than continuous 60-minute native S2S streaming.

---

## 5. Key Engineering Challenges (Where the Moat Lives)

1. **Multi-Party Turn-Taking & Endpointing:** Simple silence thresholds break in group calls. Combine explicit invocation (wake word + manual trigger) with semantic turn detection (evaluating whether an utterance addressed to the agent is syntactically complete) before firing a spoken response.
2. **False-Positive Control in Fact-Checking:** Even a 5% false-positive rate destroys trust. Strict separation of *opinions/hypotheticals* vs. *verifiable claims*, mandatory source citations, and silent chat/hand-raise delivery are critical safeguards.
3. **Host Permissions & Lobby Friction:** Enterprise Zoom/Teams rooms frequently lock waiting rooms, block external bots, or mute participants. Build automated chat prompts requesting unmute permissions and a graceful read-only/chat-only fallback mode.
4. **Concurrency & State Synchronization:** Prevent Loop A (voice reply) and Loop B (background check) from producing contradictory or duplicate outputs by maintaining a shared, timestamped meeting state store.

---

## 6. Market Landscape & Productization Strategy

### Competitive Snapshot

| Product | Platforms | Active Voice in Call? | Paid Traction / Pricing | Core Strength / Gap |
| :--- | :--- | :--- | :--- | :--- |
| **Claude Meetings** | Google Meet (beta) | No (chat & artifacts only) | Claude Team/Enterprise | Strong live docs/slides/sheets; locked to Claude subscription & single platform in beta. |
| **Otter.ai** | Zoom, Meet, Teams + Botless | No (private nudges) | 40M+ users, $100M+ ARR; ~$19.99/user/mo | Massive distribution & MCP; mostly passive, limited mid-call code-switching. |
| **Fireflies.ai** | Multi-platform | Sidebar/Chat ("Ask Fred") | 1M+ companies; from $10/user/mo | Enterprise CRM workflows & compliance; not a vocal participant. |
| **MeetGeek** | Zoom, Meet, Teams | Yes (autonomous calls) | From $9.99/user/mo | Script/scenario-driven voice agents; less focused on open-ended live fact-checking. |
| **Sidekick Pro** | Zoom, Meet, Teams | Yes (speaks on demand) | Business from $49/mo | Closest UX peer (quiet by default, speaks when called); early scale. |
| **Fellow / Granola** | Cross-platform | No | From $7 to $14/mo | Proves enterprise sensitivity to intrusive bots and governance. |
| **Zoom AI / Copilot / Gemini** | Native suites only | Mostly sidebar Q&A | Bundled in enterprise | Zero join friction, deep native data; zero cross-platform portability. |

### Productization & Go-To-Market Thesis
* **Cross-Platform Integration is Mandatory:** Building a standalone video-conferencing tool is a distribution trap. Seamless calendar auto-join and link-based joining across Zoom, Google Meet, and Teams is the correct delivery surface.
* **Avoid Generic Positioning:** Competing head-on as a "generic meeting notetaker" pits the product against bundled big-tech suites and $100M+ ARR incumbents. Differentiate via one of three focused wedges:
  1. **High-Stakes B2B Verticals (Strongest Willingness to Pay):** Sales engineering / technical discovery calls (live docs/pricing/compliance lookup), structured interviews & client onboarding, or board/financial/legal reviews (verifying spoken figures against source decks).
  2. **Model-Agnostic & MCP-First BYO-Knowledge:** Unbundled, multi-platform alternative to Claude Meetings connecting directly to Notion, Linear, Drive, databases, and custom MCP servers.
  3. **Multilingual & Code-Switched Teams:** Serving Indian and global multilingual markets where Western incumbents fail on accents and mid-sentence language switching.

---

## 7. Phased MVP Roadmap

* **Phase 1 — Core Passive Voice & Source-Diarized Transcript:**
  * Integrate Recall.ai or MeetStream with LiveKit/Pipecat + Sarvam (`saaras:v4` + `bulbul:v4-flash`) / Deepgram router.
  * Implement dual invocation (spoken wake word + chat `@mention`/button trigger), barge-in, web search tool calling, and per-speaker cleaned transcript export.
* **Phase 2 — Silent Background Fact-Checker:**
  * Add async Loop B worker over a rolling 30 to 60 s transcript window connected to Tavily/Exa and uploaded meeting docs (RAG).
  * Deliver cited verification cards in meeting chat + virtual Raise Hand signal.
* **Phase 3 — Live Artifacts & Workspace Integrations:**
  * Add Loop C generators for structured docs, comparison tables, slides, and CSVs triggered mid-call or post-call.
  * Add MCP connectors, calendar auto-join, and multilingual document translation exports.

---

## 8. Open Decisions for Next Reasoning / Build Step

Any AI system or engineer continuing from this brief should resolve these implementation choices next:
1. **Orchestration Framework:** Select **LiveKit** (best for production WebRTC, multi-participant state, and scaling) vs. **Pipecat** (fastest Python prototyping and pipeline customization).
2. **Meeting Bridge Provider:** Evaluate **Recall.ai** vs. **MeetStream.ai** on pricing, Teams/Meet/Zoom raise-hand API support, and regional latency (especially India/APAC).
3. **Initial Target Wedge:** Lock one primary launch persona (e.g., Sales Engineering teams, Indian SMB/Enterprise multilingual teams, or Technical Recruiting) to shape default prompts, MCP integrations, and artifact templates.
4. **Wake-Word Mechanics:** Decide between transcript-level wake-word detection on `saaras:v4` partials (simplest, zero extra model) vs. dedicated acoustic keyword spotting (lower latency, immune to STT misspellings of the agent name).
5. **Privacy & Consent UX:** Define recording disclosure banners, PII redaction, and zero-retention vs. workspace-memory policies.