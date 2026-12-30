# Hardening pass, 04-Dec-2026

Six review reports sit beside this file: `architecture.md`, `code-review.md`, `retro.md`, `realtime-lifecycle.md`, `security-llm.md` and `tests.md`. Each finding listed below was checked against the code before it was fixed. Every fix comes with a test that fails without it.

Checks after the pass:
- backend: ruff and pyright clean; 1024 tests pass. In one of five full runs one test failed and wouldn't reproduce; it is probably one of the real-sleep timing tests `tests.md` flags (`test_floor.py`, the answering tests).
- frontend: eslint and tsc clean; 227 tests pass.

## Fixed

| Finding | What was wrong | Fix |
|---|---|---|
| security F1 | A crafted PDF (one image shared by many pages) blew up to many GB while being split. The size check only ran after every page was in memory, so one upload could kill the process and every live meeting. | `materials/documents.py` keeps a running total and stops as soon as it passes `MATERIAL_MAX_UNPACKED_MB`. Tests: `tests/materials/test_documents.py` |
| security F3 | OpenRouter could route transcripts and Internal passages to providers that keep or train on them. | `provider.data_collection: "deny"` in `llm/openrouter.py`. |
| code-review S-B3, arch B5 | Figures were extracted four ways. Web Lookup privacy missed a figure written differently ("72.00" vs "72", "७२" vs "72"), so it could reach TinyFish. | One `core/figures.py` (`figures`, `canonical`), used by the Verifier, Web Lookups and the answer guardrails. |
| tests G-1, security F4 (part) | The amount guardrail matched bare digits and ignored units. With "40 lakh" and "3:30" said, "40 crore", "Rs 3 lakh", "12 lakh" and "30 percent cashback" passed. | `answers/guardrails.py` compares each amount's value in units (40 lakh = ₹40,00,000 ≠ 40 crore) and each discount against percentages actually stated. "thousand" is added as a scale. |
| tests G-2 | The streamed echo check looked only at the last 52 words, so one long chunk could carry the instructions past it. | It checks every word since the last check. |
| spec P-L2-1 | A Material in the Trash still showed in Verdicts (Corrections with quotes) and Ask citations for up to 7 days. Ticket 24 says it leaves at once. | `VerdictRepository.of_meeting(..., trashed=)` and `AskRepository.conversation(..., trashed=)` treat trashed Materials as gone; the routes pass the meeting's Trash. |
| realtime RL-01 | Deleting a meeting mid-call never ran the "meeting over" listeners. Its warm Bulbul sockets, floor and page state leaked until restart. | `Meetings.delete` calls `on_over` for a meeting that was joining or in call. |
| realtime RL-02 | A question still on its way after the meeting ended re-opened warm Bulbul streams that nothing would release. | `VoiceAnswers` remembers meetings it forgot and ignores their late questions and page `ready`. |
| realtime RL-03 | Voice cleanup waited behind the Verifier's whole post-call pass. | `main._over` runs the listeners at once. |
| realtime RL-04 (simultaneous Wake Phrases) | A second question waiting more than `VOICE_QUEUE_MAX_S` behind a spoken answer was dropped silently. | It is answered in chat with "(answered here: I was still answering someone else)". |
| realtime RL-08 | A database error for one meeting cancelled every meeting's Agent check that round. | Each meeting's check is contained. |
| realtime RL-12 | Rate-limiter keys of finished meetings stayed in memory for the life of the process. | Idle keys are dropped on each acquire. |
| realtime RL-15 | A Bulbul socket that closed right after the handshake escaped the TTS error types and killed the refill task. | It is mapped to a retryable error. |
| realtime RL-17, security | pydantic validation messages, which quote the input, put fragments of chat, transcript and model text in the logs. | `core.logs.shape_of(error)` logs only where and why validation failed (Recall, Sarvam STT/TTS, OpenRouter, TinyFish, Clerk). An unrecognised Recall message is now one WARNING line, with no traceback. |
| code-review S-B10/S-B11/S-F11 | Swallowed or mislabelled exceptions: `suppress(Exception)`, "didn't come in time" logged for any error, `.catch(() => undefined)`. | Removed, split, or logged. |
| code-review S-B2, arch B4 (part) | `EXCLUDED_DOMAINS`, `excluded`, the domain and same-page helpers were copied in `answers/web` and `verifier/web`. | One `core/sites.py`. |
| code-review S-F1/S-F14 | Two different `CopyButton`s; a hook living inside `LiveTranscript.tsx`. | `components/common/CopyButton.tsx` and `hooks/useFollowLatest.ts`. |
| arch move map | `frontend/components` was 41 flat files. | Feature folders named by the glossary: `shell/`, `common/`, `meetings/`, `panel/`, `transcript/`, `verdicts/`, `ask/`, `materials/` (plus `auth/`, `ui/`). Documented in `docs/agents/architecture.md`. |
| tests D-1…D-10 | Tests that pinned prompt wording, copy, constants or layout, or duplicated the access sweep. | Deleted. The four one-line access tests became one table. |

## Second pass, same day

Done:
- **Settings:** 100 → 36. Tuning knobs are now defaults on each module's `*Limits`/`*Timing` dataclass.
- **Composition (B2):** the pipeline is built in the lifespan, and listeners subscribe through `Meetings.when_over` and `MeetingMaterials.when_purged`.
- **Voice (B3):** voice is one `voice.Voice` façade (`app/voice/service.py`).
- **Floor (RL-05, RL-06):** floor state is per connection, and a speaker whose transcription fails lets go of the floor.
- **Meeting ending mid-answer (V-2):** the answer stops, and questions queued behind it are dropped.
- **Spec mismatches:**
  - **P-L3-1:** TinyFish limits leave the web Finding Unverifiable, while outages are still retried. Searching also stops once the day's fetches are spent.
  - **P-L3-3:** ticket 26 and ADR 0011 are amended to match the code: `not_checkable` means not checkable on the web, so the Claim is still judged against Materials.
  - **P-L3-4:** the desktop notification no longer says what the Correction is. ADR 0003 and ticket 18 are amended.
  - **P-L4-4:** voice is forced off when Recall transcribes.
- **Frontend:**
  - `MeetingDetail.test.tsx` is split per area on `test/meeting-page.ts`.
  - LiveTranscript, AskChat, MeetingDetail and AnswerSources are split.
  - `lib/api/*` sits behind an index.
  - Prettier is added.
- **Backend tests:**
  - Shared fakes are in `tests/fakes/`.
  - New tests cover Clerk algorithms and claims, owner-only routes against a Delegate, and ingest retries and takeover.
  - The floor and answering tests no longer flake.
  - A guard stops unit tests from reaching the network.
  - Scoped mutmut covers 18 pure modules; accepted survivors are listed in `backend/tests/MUTATION.md`.
- **Checks:** `./check.sh` runs format, lint, types, eight import-linter contracts and the tests.

## Third pass, 05-Dec-2026

Every finding left open above is now fixed or recorded. Each fix has a test that fails without it.

**Security (`security-llm.md`):**
- **F2, per-account cost limits:**
  - Joins: `JOINS_PER_HOUR` per Owner, at most `ACTIVE_MEETINGS_PER_OWNER` at once, both checked under a per-Owner lock.
  - Asks: also `ASKS_PER_HOUR` per person across meetings.
  - Uploads: `UPLOADS_PER_HOUR` per uploader, checked before any parsing.
  - Exports: `EXPORTS_PER_MINUTE` per meeting. A cached export for the same Transcript and options is served again without counting.
  - A refusal gets a 429 with `Retry-After`, or a 409 for too many active meetings.
- **F4, the asker's own figures:** an answer for the meeting may state only figures from what others said, what was shared or what was found online.
- **F6, redaction:** Presidio and detect-secrets (`app/privacy`) replace identifiers and credentials with placeholders before any text reaches a model provider, and put them back in the answer (ADR 0017).
- **F5, moderation and chat mute:** questions and answers are moderated, and the host can mute chat answers mid-call.
- **F7, display names:** the model reads its own lines as "CoCall (you)" and a guest named CoCall as a participant. The voice listener no longer ignores anyone by name; the Agent's own audio is in no participant's stream (ADR 0015).
- **F8, Clerk:** `sid` and `azp` are required.
- **F9, untrusted files:** parsing an upload runs in a sandbox child process (`materials/sandbox.py`). The child has a wall-clock timeout, `RLIMIT_DATA` and `RLIMIT_CPU`, and forks from a fork server that has preloaded the reading code. The limit was checked in a Linux container.
- **F10, revoked access:** the live websocket re-checks access every 15 s and closes with 1008.
- **F11, tokens:** only the sha256 of each ingest and voice token is stored (migration 0016). Outside development, both base URLs must be https.
- **F12, smaller items:**
  - API docs are served only in development.
  - TinyFish URLs that aren't http(s) are dropped.
  - Exported meeting links have no query string.
  - Logs carry participant keys, not names, and refusals give their length, not their text.
  - Export cleaning falls back to the words as spoken when the model adds a word, adds or drops a negation, or drops most of the text (`export/meaning.py`).
  - Web queries refuse a proper noun from the Materials that the asker didn't say.

**Spec (`code-review.md`):**
- **P-L2-2…7:**
  - A failed sharing change can be retried.
  - Answers in the meeting name their sources.
  - A CSV part reads "sheet <name>".
  - `#page=` is added only for PDFs.
  - "Delete permanently" is in the first delete dialog.
  - Keeping Asks is recorded in ADR 0018.
- **P-L3-2:** the meeting's client name is kept out of web queries.
- **P-L3-5:** the ✓ shows beside Corrections and opens on hover.
- **P-L3-6:** Corrections show their quote.
- **P-L4-1, 2, 3, 5, 6, 7:**
  - A phantom "CoCall" no longer wakes the listener.
  - The tickets record the filler's removal, cloned voices and the constants.
  - The copy and the architecture map are fixed.

Checks after the pass: `./check.sh` passes. That covers ruff, pyright, the nine import-linter contracts, 1279 backend tests (1 skipped: the memory-limit test, which runs only on Linux) and 246 frontend tests with eslint, tsc and prettier.

## Still open

- **Commit:** nothing is committed.
- **CI and a pre-commit hook:** not set up yet, by request.
- **macOS memory limit:** macOS refuses `RLIMIT_DATA`, so in local development only the sandbox's timeout holds. Production runs on Linux, where the memory limit is enforced.
- **Negations inside verbs:** Tamil, Telugu, Kannada and Malayalam often build a negation into the verb. The export check can't see those unless the model has to add a new word to flip one.
