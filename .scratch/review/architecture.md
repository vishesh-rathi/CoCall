# Architecture review: CoCall backend and frontend

- **Method:** the `improve-codebase-architecture` skill. It uses the `codebase-design` vocabulary: module, interface, depth, seam, adapter, leverage, locality, and the deletion test.
- **Scope:** read-only. Nothing in the code is committed, so I read files directly. There was no git history to locate hot spots, so I weighted the largest and most cross-cutting modules.
- **Inputs:** I read `docs/agents/architecture.md`, `docs/agents/coding-standards.md`, `GLOSSARY.md` and the ADR list first.
- **Verification:** every finding below was checked in the code. Line numbers refer to the files as they stand today.

Severity scale:
- **high:** it costs time on most feature changes, or it is a latent correctness hazard.
- **med:** real friction or duplication in one area.
- **low:** a tidy-up.

---

## Ranked findings (backend)

### B1. Tuning knobs are environment settings, so each constant is written five times. Severity: high

- **Where:**
  - `backend/app/core/config.py:95-255` (100 fields; 73 of them are "Tuning")
  - `.env.example:62+` (75 commented-out knobs)
  - every `*Limits`/`*Timing.from_settings`: `speech/detection.py:58`, `sarvam/stt.py:102`, `sarvam/tts.py:148`, `speech/pipeline.py:95`, `ingest/meeting_ingest.py:68`, `verifier/service.py:67`, `verifier/web.py:49`, `answers/engine.py:51`, `answers/web.py:85`, `invocations/chat.py:52`, `voice/listening.py:49`, `voice/interruptions.py:140`, `voice/answering.py:80`, `materials/safety.py:114`
  - `main.py:139-290`
- **Evidence.** The coding standard (`coding-standards.md`) says:

  > Configuration comes from `app.core.config.Settings` only, and stays a small fixed set. A new setting must be something an operator really varies per deployment; anything else is a named constant in the module that owns it.

  The code has 100 settings, and every tuning knob is read exactly once outside `config.py`. I grepped each field. Examples are `speech_piece_breath_s`, `sarvam_contended_idle_s`, `voice_duck_after_ms` and `ingest_store_attempts`.

  One constant, for example the backchannel window, lives in five places:
  1. the `Settings` field and its docstring (`config.py:231`);
  2. the commented line in `.env.example`;
  3. the dataclass field (`InterruptionTiming`);
  4. the `from_settings` mapping (`voice/interruptions.py:140-146`);
  5. the cross-field validator (`config.py:278-285`).

  `DetectionTiming.from_settings` also reads voice knobs (`speech/detection.py:79-84`), so speech detection is coupled to voice settings through `Settings`.

  Modules also need a third construction path: `X.from_settings(defaults())`, 24 call sites. Examples are `DEFAULT_TIMING = StreamTiming.from_settings(defaults())` (`sarvam/stt.py:117`) and `self._limits = limits or AnswerLimits.from_settings(defaults())` (`answers/engine.py:289`).
- **Why it is real.** Each knob must be kept in sync across those five places, and none of them has ever been set in an environment: `.env.example` ships all 75 commented out ("leave it commented out unless retuning"). Tests never set them through `Settings` either. They build the dataclasses directly, for example `IngestLimits(queue_chunks=100, ...)` in `tests/ingest/test_meeting_ingest.py:133`. So the env-var layer is never used as a seam.
- **Fix.** Keep the frozen dataclasses, because they are the real test seam. Give their fields defaults, and delete `from_settings` for pure tuning:

  ```python
  @dataclass(frozen=True, slots=True)
  class IngestLimits:
      queue_chunks: int = 2_000
      finalize_grace_s: float = 15.0
      store_attempts: int = 3
  ```

  - Then `limits: IngestLimits = IngestLimits()`, and `defaults()` is no longer needed by those modules.
  - Keep only the settings an operator really varies:
    - keys and URLs
    - models and thresholds
    - `TRANSCRIPTION_SOURCE`
    - `SARVAM_MAX_CONCURRENT_STREAMS`
    - TinyFish plan limits
    - per-person rate limits (`ASKS_PER_MINUTE`, `INVOCATIONS_*`)
    - `MATERIAL_MAX_UPLOAD_MB`
    - `VOICE_SPEAKER(S)`
    - `ANSWER_WEB_SEARCH`
    - logging

    That is about 30 settings.
  - Move cross-field invariants (`sentence_pause < turn_pause`, etc.) into `__post_init__` of the dataclass that owns them, or into a unit test of the defaults.
- **What it removes.** About 160 lines of `config.py`, about 150 lines of `from_settings`, 75 lines of `.env.example`, and roughly 15 constructor arguments in `main.py`.
- **Risk.** Low. Behaviour is unchanged at the defaults. Retuning in production now needs a deploy, which is what the standard asks for.
- **Confidence:** high.

### B2. `main.py` hand-wires cycles with late binding (three ad-hoc fan-outs, `_LateVoice`, three `lambda: voice_answers`). Severity: high

- **Where:**
  - `main.py:122-127` (`_LateVoice`, used at `:310`)
  - `:147-152` (`purged_listeners`)
  - `:163-168` (`page_listeners`)
  - `:179-180`, `:312-317` (`over_listeners`)
  - `:271-291` (`lambda: voice_answers`)
  - `:360-419` (`_LateVoice`, `_show_listening`, `_overheard`, `_answer_aloud`, `_soon`, `_over`)
- **Evidence.**

  ```python
  # Told of each Material purged for good; filled in once its listeners exist.
  purged_listeners: list[Callable[[MaterialId], Awaitable[None]]] = []
  ...
  on_invocation=partial(_answer_aloud, background, lambda: voice_answers),
  ```

  The same "list of async callbacks, call each in turn" pattern is written three times, once each for `forget_purged`, `page_reported` and `_over`, and only `_over` contains failures.

  `SpeechPipeline` is built *outside* the lifespan (`:123`), before anything it needs exists. That is the only reason `_LateVoice` exists.

  `phase_of` (`:186-192`) re-states the meeting-over rule that `meetings/service.py:37` already owns (`_OVER = (MeetingStatus.ENDED, MeetingStatus.FAILED)`). `voice_on` (`:182-184`) is also a meeting query written in `main`.
- **Why it is real.** The composition root is 466 lines and is the hardest file to change. Adding any "when X happens, also do Y" means another list, another closure and a comment saying "filled in once …".
- **Fix:**
  1. Build `SpeechPipeline` inside the lifespan. The `create_app(speech=...)` override still works, and `listen=voice.listen` can be passed directly, so `_LateVoice` goes away.
  2. Add `Meetings.phase_of(meeting_id) -> MeetingPhase` and `Meetings.voice_on(meeting_id)`, or put them on the repository. The two closures and the duplicated status tuple go away.
  3. Deepen voice (B3). That removes `page_listeners`, `voice_over` and the three lambdas.
  4. Replace the remaining two fan-outs with one 10-line helper in `core`:

     ```python
     class Hooks[T]:
         def __init__(self) -> None: self._fns: list[Callable[[T], Awaitable[None]]] = []
         def add(self, fn): self._fns.append(fn)
         async def __call__(self, arg: T) -> None:
             for fn in self._fns:
                 try: await fn(arg)
                 except Exception: log.exception("Hook failed for %s", arg)
     ```

  5. Use one `httpx.AsyncClient` instead of four (`:200-203`). httpx pools connections per host anyway.
- **Risk.** Medium. Lifespan ordering matters. Run `tests/api` (which all go through `create_app`) as the guard.
- **Confidence:** high.

### B3. Voice is two shallow halves wired together in `main` (`VoiceListening` ⇄ `VoiceAnswers` ⇄ `VoicePages`). Severity: high

- **Where:**
  - `voice/listening.py:90-140`
  - `voice/answering.py:244-361`
  - `voice/page.py`
  - `main.py:163-178`, `:271-291`, `:312-315`, `:391-402`
  - `api/deps.py:34-39` (`VoiceControl`), `:56-58`
- **Evidence:**
  - `VoiceListening` takes `on_invocation`, `on_listening` and `overheard` callbacks that all point at `VoiceAnswers`.
  - `VoiceAnswers` takes `floor=listening.floor` back.
  - `VoicePages` reports to `VoiceAnswers.on_report` through `page_listeners`.
  - Winding down needs three calls (`listening.forget`, `voice_pages.forget`, `voice_answers.forget`).
  - `Services` carries three voice fields (`voice_pages`, `voice`, `live_voice`).
  - `VoiceControl` is a protocol with one adapter and no fake (`grep "def mute" tests` finds nothing).
- **Deletion test.** If you deleted the seams between these three classes, complexity would *concentrate* in voice instead of `main.py`. That is the signal.
- **Fix.** One deep module, `voice.Voice`, with this interface:
  - `listen(meeting_id) -> MeetingListener | None` (the `speech.Listen`)
  - `page_opened(meeting_id, socket)`
  - `mute(meeting_id, muted)` / `is_muted`
  - `state(meeting_id)`
  - `forget(meeting_id)`

  It is constructed with `answers`, `tts`, `chat`, `record`, `voice_on` and `rates`. Floors, listening, pages and answering become internal seams.

  `main` wires one object. `Services.voice` replaces the three fields, and `VoiceControl` is deleted.

  **Tests:** a facade test feeds speech signals into `listen()` and asserts page frames on a fake `PageSocket`. Keep `test_answering.py` and `test_listening.py` as internal-seam tests, or fold them in.
- **Risk.** Medium (about 1,500 lines of voice touched only at construction).
- **Confidence:** high.

### B4. One web-privacy concept is implemented twice, and two `WebSearch` protocols sit in front of one adapter. Severity: high

- **Where:**
  - `answers/web.py:25-39` vs `verifier/web.py:22-36` (an identical 13-domain `EXCLUDED_DOMAINS`)
  - `answers/web.py:110-116` vs `verifier/web.py:290-296` (`domain_of`/`excluded` vs `_domain`/`_excluded`)
  - `answers/web.py:190-192` vs `verifier/web.py:223-226` (`_same_page`)
  - `answers/web.py:127-143` `private_safe_query` vs `verifier/web.py:113-125` `is_private_safe`
  - `answers/web.py:45-72` vs `verifier/web.py:80-85` (the two `WebSearch` protocols)
- **Evidence:**

  ```python
  # answers/web.py
  def excluded(url: str) -> bool:
      domain = domain_of(url)
      return any(domain == d or domain.endswith("." + d) for d in EXCLUDED_DOMAINS)
  # verifier/web.py
  def _excluded(url: str) -> bool:
      domain = _domain(url)
      return any(domain == d or domain.endswith("." + d) for d in EXCLUDED_DOMAINS)
  ```

  `tinyfish` imports `verifier`'s `SearchResult`/`Page` and so satisfies `verifier.WebSearch`. `answers` re-declares the same shape structurally (`FoundResult`, `FetchedPage`) to avoid importing `verifier`.
- **Why it is real.** It is the same guardrail (ADR 0016) in two copies that already disagree:
  - `answers` caps queries at 14 words and checks figures against *all private text*.
  - `verifier` checks figures against the Claim only, with a stronger normaliser (`evidence.figures`; see B5).

  A domain added to one exclusion list will be missed in the other.
- **Fix.** Create one module that owns "the web, safely" (say `app/web.py`, or a deepened `answers/web.py` that `verifier` imports). It holds:
  - the `SearchResult`/`Page` types
  - the single `WebSearch` protocol
  - `EXCLUDED_DOMAINS` and `excluded()`
  - one `private_safe(query, *, said: str, private: Iterable[str], names)` built on the shared figure normaliser
  - `same_page`

  `tinyfish` then depends on that module, not on `verifier`.

  **Tests:** one table test of `private_safe` covering both call styles.
- **Risk.** Low to medium. Unifying the two privacy rules is a behaviour change, so decide which is stricter.
- **Confidence:** high.

### B5. "Figures in text" is extracted four different ways. Severity: med-high

- **Where:**
  - `answers/web.py:119-124`
  - `answers/guardrails.py:27,40-44,77-81`
  - `verifier/evidence.py:39-55`
  - `export/numbers.py:40-80`
- **Evidence:**

  ```python
  # answers/web.py
  return {f.replace(",", "").rstrip(".") for f in _FIGURE.findall(text)}
  # answers/guardrails.py
  return {f.replace(",", "") for f in _DIGITS.findall(text)}
  # verifier/evidence.py: canonical "6.50"→"6.5", native digits→ASCII
  ```

- **Why it is real.** Only `verifier.evidence.figures` and `export.numbers` treat "6.50" and "6.5", or "४०" and "40", as the same value. As a result:
  - `answers.guardrails.unsafe_reason` will drop a meeting answer saying "₹6.50 lakh" when the source said "6.5 lakh". That is a false positive, and the Agent goes quiet.
  - `private_safe_query` can let a native-digit figure through. I verified this by reading the code; there is no test for it yet.
- **Fix.** Make one figures module, for example `transcript/figures.py` or `core/figures.py`, the one owner of numeric identity:
  - `figures(text) -> set[str]` is canonical: commas dropped, trailing zeros dropped, all scripts' digits treated alike.
  - `export.numbers` keeps its date layer on top of it.

  **Tests:** the existing `verifier` and `export` number tests move onto it, plus "6.50/6.5" and "४०/40" cases for `answers`.
- **Risk.** Low.
- **Confidence:** high.

### B6. Feature friction: each live message type is a separate hub, field, subscription and generator. Severity: med

- **Where:**
  - `main.py:170, 194-195`
  - `api/deps.py:50-58`
  - `api/routes/transcript.py:75-145`
- **Evidence.** There are three hubs, `Live[Utterance]`, `Live[Verdict]` and `Live[VoiceState]`. Each needs:
  - its own `Services` field (`live`, `live_verdicts`, `live_voice`);
  - its own `subscribe` in the websocket;
  - its own `_xxx_messages` generator and `start_soon`.
- **Why it is real.** A fourth message type, say "Material ready", means editing four files plus `create_app`. The frontend mirrors this (see F-D2).
- **Fix.** Use one `Live[LiveEvent]` per process. `LiveEvent` is a tagged union, for example `UtteranceStored | VerdictGiven | VoiceChanged` dataclasses, or `(type, payload)`. Publishers publish typed events, and the websocket has one subscription and one `match` that builds the view.

  **Tests:** `tests/api/test_transcript.py` stays as the guard.
- **Risk.** Low to medium. Every subscriber now receives all types, which is fine: there is one websocket per Panel.
- **Confidence:** high.

### B7. `logs.py` builds 13 handlers plus an exclusion filter, where one handler plus one filter would do. Severity: med

- **Where:** `core/logs.py:22-38, 79-141`. The architecture doc also says "a new top-level module gets an area in `core.logs.AREAS`".
- **Evidence.** It has `_AreaHandler` per area forwarding to a shared `RotatingFileHandler`, and `_NotInAnyArea` on the root to undo double-logging. `reset_logging` then walks every area to undo it.
- **Fix** (about 20 lines replace about 90). Attach one `RotatingFileHandler` to `""`, `uvicorn.error` and `uvicorn.access`, with this filter:

  ```python
  class _Area(logging.Filter):
      def filter(self, r: logging.LogRecord) -> bool:
          top, _, rest = r.name.partition(".")
          r.area = _ALIASES.get(rest.split(".")[0], rest.split(".")[0]) if top == "app" else \
                   "server" if top == "uvicorn" else "other"
          return top in ("app", "uvicorn") or r.levelno >= logging.WARNING
  ```

  `_ALIASES` keeps today's groupings (`aws`→`materials`, `tinyfish`→`verifier`, `llm`→`export`, …) if they are still wanted. A new module then gets an area for free.
- **Risk.** Low. `tests/core/test_logs.py` guards it.
- **Confidence:** high.

### B8. The two Sarvam websocket adapters duplicate pacing, retry and connect error-mapping. Severity: med

- **Where:**
  - `sarvam/stt.py:49-50, 73, 300-338, 364-369`
  - `sarvam/tts.py:104-105, 132, 590-641, 690-698`
- **Evidence.** Both have the same `_loop_seconds`, the same `_RetryableError` and a byte-identical `_wait_for_pace`. Both retry with `timing.retry_backoff_s * 2**attempt` and the same `except (OSError, TimeoutError, WebSocketException)` → `_RetryableError`. Both have a `_from_http_status` and a separate `*Timing` dataclass that share three fields (`open_spacing_s`, `retry_backoff_s`, `max_open_attempts`).
- **Fix.** Add `sarvam/_socket.py` with:
  - a `Pacer(spacing_s)` exposing `async wait()`;
  - `async def connect_paced(pacer, connect, *, attempts, backoff_s) -> ClientConnection`, which retries `_RetryableError`;
  - the shared HTTP-status mapping, parameterised by error class.

  STT and TTS keep only their handshakes (`session.begin` vs config plus `_settle`) and the TTS voice fallback.
- **What it removes.** About 60 lines; pacing is then tested once.
- **Risk.** Low.
- **Confidence:** high.

### B9. Route view models copy dataclasses field by field. Severity: low-med

- **Where:**
  - `api/routes/verdicts.py:46-98`
  - `api/routes/asks.py:62-92`
  - `api/routes/materials.py:41-53`
  - `api/routes/transcript.py:39-65`
- **Evidence.** `verdicts.py` `FindingView.of` is 28 lines of `MaterialCitationView(material_id=cited.material_id, filename=cited.filename, ...)`, where the view fields equal the dataclass fields.
- **Fix.** Add `model_config = ConfigDict(from_attributes=True)` to `MaterialCitationView`, `WebCitationView` and `FindingView`, then:

  ```python
  findings=[FindingView.model_validate(f) for f in verdict.findings if f.outcome is not Outcome.UNVERIFIABLE]
  ```

  The citation union is discriminated by `kind`. Either add `kind` as a `ClassVar`/property on the domain dataclasses, or keep a 3-line `match` for that union alone.

  `UtteranceView` and `AskView` have real renames (`speaker`, `code_mixed_text`, `passage=c.text`, `site=w.domain or w.site`), so leave those `of`s.
- **What it removes.** About 35 lines.
- **Risk.** Low.
- **Confidence:** high for verdicts, medium for the union handling.

### B10. Single-adapter protocols that only add indirection. Severity: low

- **Where:**
  - `meetings/service.py:63-71` `MeetingContents`
  - `api/deps.py:34-39` `VoiceControl`
- **Evidence:**
  - `MeetingContents` has one adapter (`MeetingMaterials`) and no fake: `grep withdraw_meeting tests` finds nothing, so the tests use the real `MeetingMaterials`.
  - `meetings → materials` would create no cycle: `materials` imports only `core`, `llm` and `transcript`.
  - `VoiceControl` has one adapter and no fake. `deps.py` already imports `voice.page`.
- **Keep these protocols** (each has two adapters: the vendor plus a test fake): `MeetingBridge`, `KnowledgeBase`, `WebSearch` (after B4), `Model`, `StreamingModel`, `DecisionModel`, `Authenticator`, `Synthesis`, `SpokenAnswers`, `Speech`, and both `MeetingChat`s.

  The two `MeetingChat` protocols are identical (`invocations/chat.py:76`, `voice/answering.py:133`). Move one copy to `bridge.py`, beside `ChatMessage` and `CHAT_LIMIT`.
- **Fix:**
  - Import `MeetingMaterials` in `meetings` (the architecture doc's dependency line changes).
  - Delete `VoiceControl`; it goes anyway with B3.
  - Merge the two `MeetingChat`s.
- **Risk.** Low.
- **Confidence:** high.

### B11. `create_app` has 14 override parameters. Severity: low-med

- **Where:** `main.py:96-112`.
- **Evidence.** Its parameters are `speech`, `model`, `fast_model`, `voice_model`, `tts`, `transliterator`, `authenticator`, `knowledge_base`, `web`, `decision_models`, `sarvam_stt_url`, `agent_poll_interval_s` and `indexing_poll_interval_s`.
- **Fix.** One frozen `Adapters` dataclass, with every field `None` meaning "build the real one". Tests then pass `Adapters(model=..., web=...)`. The poll intervals become B1-style dataclass defaults that tests replace.

  Adding a vendor then means one field, not a parameter, a docstring line and an `or` expression.
- **Risk.** Low.
- **Confidence:** high.

### B12. The upload size cap is enforced three times. Severity: low

- **Where:**
  - `api/upload_limit.py` (86 lines; the middleware cuts the body off as it streams)
  - `api/routes/materials.py:96-101` (`file.read(max_bytes + 1)` plus 413)
  - `materials/safety.py:218-221`
- **Fix.**
  - Keep the middleware, since Starlette spools multipart bodies to disk before the route runs, so it is the real guard.
  - Keep `safety.check_upload`, since it is the domain rule for non-HTTP callers.
  - Delete the route check.
- **Risk.** Low.
- **Confidence:** medium-high. The middleware allows a 1 MB multipart overhead, so the route check catches a file between `max` and `max + 1 MB`, but `safety` catches that too.

### B13. Clerk JWKS caching is hand-rolled. Severity: low

- **Where:** `clerk/authenticator.py:171-198` (`_key`, `_may_refetch_keys`, `_fetch_keys`, with a lock and a refetch interval).
- **Option.** PyJWT's `jwt.PyJWKClient(url, headers=..., cache_keys=True)` does kid lookup and refetch. However, it is synchronous (urllib), so it would need `anyio.to_thread`, and tests would move off `respx`. Clerk's networkless verification with the instance's PEM key (`CLERK_JWT_KEY`) would remove JWKS fetching entirely: one setting, `jwt.decode(token, pem, ...)`.
- **Recommendation.** Only worth doing if this code needs to change anyway.
- **Risk.** Low to medium.
- **Confidence:** medium (check against Clerk's docs).

### B14. Speech detection carries voice concerns. Severity: low (note only)

- **Where:** `speech/detection.py:51-55, 77-84`; `speech/pipeline.py:308-325, 508-546`.
- **What it is.** `DetectionTiming` holds `voice_piece_pause`, `question_pause` and `voiced_marks`, and the pipeline sequences `SpeechHeard`/`VoicedFor` signals.
- **Verdict.** This is defensible: the VAD sees the frames first. After B1 the coupling through `Settings` disappears. The remaining seam (`SpeechListener`) is right; leave it.

---

## Ranked findings (frontend)

The full detail is in the subagent's pass, condensed here. All paths are under `frontend/`. Both tsconfig and vitest already alias `@/*`, so moves are mechanical.

### F1. `components/MeetingDetail.test.tsx` (1,096 lines) is the main tax on any meeting-page change. Severity: high

- **Evidence:**
  - `fakeBackend(` is called 33 times.
  - The same six-route map is repeated: `` `GET ${PATH}/materials/trash` `` appears 17 times, `/asks` 19 times and `/verdicts` 18 times (for example `:145-152`).
  - `fakeBackend` returns 404 for unlisted routes (`test/fake-backend.ts:28`), which becomes a page `ErrorAlert`. So a new card that fetches breaks about 18 tests.
  - The `aMeeting` fixture is copied in `MeetingSettings.test.tsx:14` and `Meetings.test.tsx:15`.
- **Fix:**
  - Create `test/fixtures.ts` (`aMeeting`, `anUtterance`, `aVerdict`, `aMaterial`, `MEETING_ID`).
  - Create `test/meeting-page.ts`, exporting `meetingPageRoutes(overrides)`, and export `Handler` from `test/fake-backend.ts`.
  - Split the test file by area:
    - wiring: `:472-535`
    - transcript: `:144-470`
    - verdicts and alerts: `:670-1006`
    - ask: `:537-668`
    - export: `:1008-1096`, which becomes `ExportMenu.test.tsx` rendering `ExportMenu` directly
- **Risk.** Low (tests only).
- **Confidence:** high.

### F2. Oversized components. Severity: high/med

Each is split along the responsibility line ranges the subagent measured:

- **`LiveTranscript.tsx` (665 lines)**
  - `transcript/LiveTranscript.tsx`: section and states.
  - `transcript/Turn.tsx`: `Turn` with private `UtteranceRow`/`Timestamp` (`:170-351, 502-515`).
  - `transcript/TranscriptStates.tsx`: `TranscriptEmpty`, `LoadingTurns`, `ListeningTail`, `DayDivider`, empty-text helpers (`:150-168, 540-641`).
  - `verdicts/VerdictNotes.tsx`: `SupportedMark`, `CorrectionNote`, `ConflictNote`, private `Citations` (`:358-500`).
  - `hooks/useFollowLatest.ts` (`:643-665`). Today a hook is defined inside a component, which breaks the hooks/ rule.
  - Add a pure `partitionVerdicts` in `lib/transcript.ts` (`:288-297`).
- **`AskChat.tsx` (724 lines)**
  - `ask/AskChat.tsx` (about 120 lines).
  - `ask/Conversation.tsx` (`:180-535`, minus the copy button).
  - `ask/Composer.tsx` with `Kbd` (`:537-655`).
  - `hooks/useStickToEnd.ts` (`:197-236`).
  - `ClearConversation` (`:657-724`) becomes about 15 lines on a shared `ConfirmDialog`.
  - The parent should own the textarea ref, which removes the manual ref merge at `:594-598`.
- **`MeetingDetail.tsx` (446 lines)**
  - `panel/MeetingHeader.tsx` (`:234-286`).
  - `panel/DetailsCard.tsx` (`:288-375`).
  - `panel/TalkTimeCard.tsx` (`:377-446`), with the arithmetic moved to `lib/meeting.ts` as `talkTime(utterances)`.
  - The `LIVE` set at `:218` duplicates `isActive` in `lib/meeting.ts:19-21`.
- **`AnswerSources.tsx` (345 lines)**
  - `sourcesOf` (`:24-115`) is pure logic but icon-typed. Move it to `lib/answer.ts`, returning a kind instead of an icon.
  - `Passage` (`:311-344`) duplicates `Citation.tsx` `MaterialCitationItem` (`:37-69`); see F5.
- **`lib/api.ts` (479 lines)**
  - It is not boilerplate: each endpoint is already a one-liner on a typed `request`. The problem is nine concerns in one file.
  - Split it into `lib/api/{http,meetings,transcript,materials,asks,export}.ts` plus an `index.ts` barrel, so none of the 40 import sites change.
  - Fold `request`/`send` into one helper that also handles `FormData` (`uploadMaterial` at `:288-292` bypasses `request`).
  - The orphaned docblock at `:102-105` belongs at `:117`.
- **`MeetingSettings.tsx` (327 lines)**
  - `:52-54` re-implements `useMeeting`.
  - Extract `Delegates`.
  - `DeleteMeeting` moves onto `ConfirmDialog`.
- **`CorrectionsCard.tsx` and `MeetingMaterials.tsx`**
  - Extract `DesktopAlertsToggle` (`:254-299`) and `MaterialRow` (`:178-257`).
  - `ConfirmDelete` moves onto `ConfirmDialog`.

### F3. The live websocket handling is an if/else chain spread across five files. Severity: med

- **Where:**
  - `lib/api.ts:117-122`
  - `hooks/useLiveTranscript.ts:30-37, 59-74, 91-99` (the trailing bare `else` assumes `verdict`)
  - `MeetingDetail.tsx:57-65`
- **Fix.** Add a pure `liveReducer(state, message)` in `lib/transcript.ts`, using `switch (message.type)` and `default: message satisfies never`. The hook then returns one state object.

  This pairs with backend B6: a new message type then touches the schema, one reducer case and its consumer.
- **Risk.** Low to medium.
- **Confidence:** high.

### F4. Signed-out error routing is repeated five times and threaded through props under two names. Severity: med

- **Where:**
  - The branch `if (failure instanceof SignedOutError) onSignedOut(failure); else setError(messageOf(failure));` appears at `ExportMenu.tsx:78`, `MeetingMaterials.tsx:73`, `useAskConversation.ts:45,64`, `MeetingsRail.tsx:39` and `useApiErrors.ts:14`.
  - `MeetingDetail` passes the same `handleError` seven times, as `onSignedOut` or `onError`.
- **Fix.** Each component calls `useApiErrors()` itself. That deletes the `onSignedOut` props on `MeetingsRail`, `ExportMenu`, `AskDock`, `AskChat` and `useAskConversation`.
- **Risk.** Medium. Two tests change to assert `router.replace("/sign-in")`.
- **Confidence:** high.

### F5. Small duplications. Severity: low-med

- **Four hand-built confirm dialogs** (`MeetingMaterials.tsx:265`, `TrashList.tsx:97`, `MeetingSettings.tsx:272`, `AskChat.tsx:657`). Replace them with one `common/ConfirmDialog` that owns `busy` and `error`: about 45 lines for about 130.
- **Polling written four ways.**
  - `Meetings.tsx:32-40` and `MeetingsRail.tsx:44-51` are identical.
  - `useMaterials.ts:43-49` and `useMeeting.ts:14-35` are the other two.
  - Fix: a `hooks/usePolling(poll, everyMs, enabled)` of about 8 lines, and a `hooks/useMeetings` shared by `Meetings` and `MeetingsRail`.
- **One language-list expression written twice** (`MeetingDetail.tsx:295-299`, `LiveTranscript.tsx:189-193`). Move it to `languagesOf` in `lib/meeting.ts`.
- **One back-link className written three times** (`MeetingDetail.tsx:102`, `MeetingSettings.tsx:79`, `Account.tsx:18`). Make a `shell/BackLink`.
- **Page/slide parsing in three places** (`lib/api.ts:325`, `Citation.tsx:64`, `AnswerSources.tsx:320`). Use `opensAtPage` in `lib/citations.ts` plus one shared `MaterialOpenLink`.
- **Two `CopyButton`s** (`LiveTranscript.tsx:516-538`, `AskChat.tsx:451-470`). Make a `common/CopyButton`.
- **A hook that renders a component.** `useCorrectionAlerts.ts:136,151` calls `createElement` on a component. Move that into `verdicts/CorrectionToast.tsx` as `showCorrectionToast()`.
- **Checked and fine:**
  - `useStored`, `useMediaQuery`, `useClickToCopy` and `useApiErrors` are small and distinct.
  - There is only one websocket site.
  - `lib/answer.ts`'s minimal Markdown parser avoids a new dependency.

### F6. One Ask-panel breakpoint is written in four places. Severity: low

- **Where:** `hooks/useAskPanel.ts:9`, `AskDock.tsx:14`, `AskDock.tsx:63` and `MeetingDetail.tsx:220-232` all encode the 1024px / 26rem / 28rem breakpoints.
- **Fix.** Put them in one `components/ask/layout.ts`, with a comment that Tailwind needs literal class strings.

---

## Frontend move map

- **Folder names** follow `GLOSSARY.md`:
  - `panel/` is the Companion Panel.
  - `verdicts/` holds Corrections, Supported Claims and Conflicting Sources. A Correction is only one kind of Verdict.
  - `ask/`, `materials/`, `transcript/` and `meetings/` match their glossary terms.
- **Rule kept:** hooks stay in `hooks/` and React-free code stays in `lib/`, as `coding-standards.md` requires. Colocating 11 small hooks would save no navigation.
- **Churn:**
  - About 80 `@/components/<Name>` import lines change across 33 files.
  - 0 `@/lib/api` sites change, thanks to the barrel.
  - The 14 auth imports don't change.
  - `npm run typecheck` catches anything missed.

| Current | New | Why |
|---|---|---|
| components/AppShell.tsx | components/shell/AppShell.tsx | Signed-in frame, used by 4 pages |
| components/Brand.tsx | components/shell/Brand.tsx | Shell, transcript and auth layout |
| components/PageHeader.tsx | components/shell/PageHeader.tsx | Page title for Meetings, Settings and Account |
| components/ThemeProvider.tsx | components/shell/ThemeProvider.tsx | Root layout provider |
| components/Account.tsx | components/shell/Account.tsx | AppShell plus Clerk profile, reached from the shell menu |
| *(new)* | components/shell/BackLink.tsx | Replaces 3 copies |
| components/ErrorAlert.tsx | components/common/ErrorAlert.tsx | 7 importers across features |
| components/EmptyState.tsx | components/common/EmptyState.tsx | 4 features |
| components/SegmentedControl.tsx | components/common/SegmentedControl.tsx | Transcript, export and materials |
| components/AiNote.tsx | components/common/AiNote.tsx | Ask, verdicts and voice |
| components/SpeakerAvatar.tsx | components/common/SpeakerAvatar.tsx | 7 importers, auth included |
| components/Tag.tsx | components/common/Tag.tsx | Panel, transcript and auth |
| components/PlatformMark.tsx | components/common/PlatformMark.tsx | Meetings, panel and auth |
| components/StatusBadge.tsx | components/common/StatusBadge.tsx | Meetings list, panel header and transcript |
| components/TrashList.tsx | components/common/TrashList.tsx | Trash of Materials and of meetings |
| *(new)* | components/common/ConfirmDialog.tsx | Replaces 4 confirm dialogs |
| *(new)* | components/common/CopyButton.tsx | Replaces 2 copies |
| components/Meetings.tsx | components/meetings/Meetings.tsx | Home page |
| components/Meetings.test.tsx | components/meetings/Meetings.test.tsx | Moves with it |
| components/JoinForm.tsx | components/meetings/JoinForm.tsx | Used only by Meetings |
| components/MeetingList.tsx | components/meetings/MeetingList.tsx | Used only by Meetings |
| components/MeetingStats.tsx | components/meetings/MeetingStats.tsx | Used only by Meetings |
| components/MeetingTrash.tsx | components/meetings/MeetingTrash.tsx | Used only by Meetings |
| components/MeetingsRail.tsx | components/meetings/MeetingsRail.tsx | Same data as Meetings (`useMeetings`) |
| components/MeetingDetail.tsx | components/panel/MeetingDetail.tsx | Companion Panel page, split per F2 |
| components/MeetingDetail.test.tsx | components/panel/MeetingDetail{,.transcript,.verdicts,.ask}.test.tsx and panel/ExportMenu.test.tsx | Split per F1 |
| *(new)* | components/panel/MeetingHeader.tsx, DetailsCard.tsx, TalkTimeCard.tsx | From MeetingDetail |
| components/SideCard.tsx | components/panel/SideCard.tsx | Only side-column cards use it |
| components/VoiceCard.tsx | components/panel/VoiceCard.tsx | Panel side card |
| components/VoiceCard.test.tsx | components/panel/VoiceCard.test.tsx | Moves with it |
| components/ExportMenu.tsx | components/panel/ExportMenu.tsx | Panel header action (Meeting Transcription) |
| components/MeetingSettings.tsx | components/panel/MeetingSettings.tsx | Per-meeting page reached from the panel |
| components/MeetingSettings.test.tsx | components/panel/MeetingSettings.test.tsx | Moves with it |
| *(new)* | components/panel/settings/Delegates.tsx, Section.tsx | From MeetingSettings |
| components/LiveTranscript.tsx | components/transcript/LiveTranscript.tsx | Transcript, split per F2 |
| *(new)* | components/transcript/Turn.tsx, TranscriptStates.tsx | From LiveTranscript |
| components/ScriptSwitch.tsx | components/transcript/ScriptSwitch.tsx | Transcript only |
| components/Citation.tsx | components/verdicts/Citation.tsx | Citation of a Finding |
| *(new)* | components/verdicts/VerdictNotes.tsx | From LiveTranscript |
| components/CorrectionsCard.tsx | components/verdicts/CorrectionsCard.tsx | Corrections |
| *(new)* | components/verdicts/DesktopAlertsToggle.tsx | From CorrectionsCard |
| components/CorrectionToast.tsx | components/verdicts/CorrectionToast.tsx | Gains `showCorrectionToast()` |
| components/AskDock.tsx | components/ask/AskDock.tsx | Ask |
| components/AskChat.tsx | components/ask/AskChat.tsx | Ask, split per F2 |
| components/AskChat.test.tsx | components/ask/AskChat.test.tsx | Tests through AskChat's interface; unchanged |
| *(new)* | components/ask/Conversation.tsx, Composer.tsx, layout.ts | From AskChat and AskDock (F6) |
| components/AnswerSources.tsx | components/ask/AnswerSources.tsx | Used only by AskChat |
| components/AnswerMarkdown.tsx | components/ask/AnswerMarkdown.tsx | Used only by AskChat |
| components/MeetingMaterials.tsx | components/materials/MeetingMaterials.tsx | Meeting Materials |
| components/MeetingMaterials.test.tsx | components/materials/MeetingMaterials.test.tsx | Moves with it |
| *(new)* | components/materials/MaterialRow.tsx | From MeetingMaterials |
| components/auth/* (AgentShowcase, AuthFields, AuthLayout, ForgotPasswordForm, SignInForm, SignUpContinue, SignUpForm, SsoCallback, AuthForms.test, PasswordField.test) | unchanged | Already a coherent feature folder |
| hooks/useApiErrors.ts | unchanged | Gains callers (F4) |
| hooks/useAskConversation.ts | unchanged | Loses `onSignedOut` |
| hooks/useAskPanel.ts | unchanged | Reads `ask/layout.ts` |
| hooks/useClickToCopy.ts | unchanged | |
| hooks/useCorrectionAlerts.ts | unchanged | Toast JSX moves to verdicts/CorrectionToast |
| hooks/useFinishAuth.ts | unchanged | |
| hooks/useLiveTranscript.ts | unchanged | Uses `liveReducer` (F3) |
| hooks/useMaterials.ts | unchanged | Uses `usePolling` |
| hooks/useMediaQuery.ts | unchanged | |
| hooks/useMeeting.ts | unchanged | Also used by MeetingSettings; returns its setter |
| hooks/useStored.ts | unchanged | |
| *(new)* | hooks/usePolling.ts, useMeetings.ts, useFollowLatest.ts, useStickToEnd.ts | F5 and F2 |
| lib/api.ts | lib/api/{index,http,meetings,transcript,materials,asks,export}.ts | F2; the barrel keeps `@/lib/api` |
| lib/api.test.ts | lib/api/*.test.ts | Split the same way |
| lib/meeting.ts (+ .test) | unchanged | Gains `languagesOf` and `talkTime` |
| lib/transcript.ts (+ .test) | unchanged | Gains `liveReducer` and `partitionVerdicts` |
| lib/answer.ts (+ .test) | unchanged | Gains `sourcesOf` |
| lib/citations.ts (+ .test) | unchanged | Gains `opensAtPage` |
| lib/time.ts, trash.ts, materials.ts, auth.ts, corrections.ts (+ tests) | unchanged | One concept per module already |
| lib/clerk-appearance.ts, lib/utils.ts | unchanged | Stryker excludes clerk-appearance by path; shadcn expects `lib/utils` |
| *(new)* | lib/hues.ts | `speakerHue` (SpeakerAvatar.tsx:6) and `languageHue` (Tag.tsx:21) are React-free |
| test/fake-backend.ts | unchanged | Exports `Handler` |
| test/fake-clerk.ts, test/fake-websocket.ts | unchanged | |
| *(new)* | test/fixtures.ts, test/meeting-page.ts | F1 |

---

## How hard is it to add, change or remove a feature?

| Change | Touches today | Hot spot | Fix |
|---|---|---|---|
| Add a tuning constant | `config.py` field and validator, `.env.example`, the dataclass, `from_settings`, `main.py` | B1 | Dataclass default only |
| Add a live message type | backend: a new `Live[T]` in `main`, a `Services` field, a subscribe and generator in `routes/transcript.py`; frontend: schema, `useLiveTranscript` state and branch, `MeetingDetail` props, about 18 tests | B6, F3, F1 | One event hub plus a frontend reducer |
| Add a "when the meeting is over / a Material is purged, also …" | another listener list or closure in `main.py`, ordered by hand | B2 | `Hooks[T]`, and real methods on `Meetings` |
| Add a vendor adapter | `create_app` parameter, docstring, `or` expression, `httpx` client, `Services` field | B11, B2 | `Adapters` dataclass, one shared `httpx` client |
| Add a side card to the meeting page | `MeetingDetail.tsx` JSX, `handleError` threading, every route map in `MeetingDetail.test.tsx` | F1, F4 | `meetingPageRoutes()` plus local `useApiErrors` |
| Change web-privacy or excluded-site rules | two modules that already disagree | B4, B5 | One web module and one figures module |
| Add a top-level backend module | `core/logs.AREAS` too | B7 | Area derived from the logger name |
| Remove Voice | about 25 backend files: `main.py` (51 mentions), `config.py` (25), `speech/detection.py`, `speech/pipeline.py`, `sarvam/tts.py`, `meetings`, `routes/transcript.py`, `deps.py`, `recall/client.py`; frontend: `VoiceCard`, `useLiveTranscript`'s voice state, the api schema, `MeetingDetail` | B3, B1, B6, F3 | A `voice.Voice` facade wired in one place. After B1, voice knobs live in voice modules, and after B6/F3 the live voice state is one event case |

## Top recommendation

1. **B1 (configuration)** first. It is mechanical, low risk, deletes the most code, and makes every later change cheaper. It also brings the code back in line with the project's own written standard.
2. **B4 and B5 together** next, because they are a latent correctness hazard: the two privacy rules and four figure parsers already disagree.
3. **B2 and B3** in one pass. Deepening voice removes most of `main.py`'s late binding.
4. **F1** before any further meeting-page work on the frontend. Then F2 for LiveTranscript and AskChat, then the move map.
