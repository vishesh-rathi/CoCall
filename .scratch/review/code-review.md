# Code review: backend/app and frontend (since 9a7523d)

Fixed point: `9a7523d`. Everything under `backend/app/**` and `frontend/**` is untracked, so all of it counts as the change. Not reviewed: `frontend/components/ui`, `node_modules`, `.next`, and tests.

Method: the code-review skill, with two axes run as parallel sub-agents. Standards was split into backend and frontend. Spec was split into L1/L2, L3 and L4. Findings marked **(verified)** were re-read in the code by the aggregator. One sub-agent claim was corrected (S-B7).

Severity: high / medium / low. Conf = confidence.

---

## Standards

Sources: `docs/agents/coding-standards.md`, `docs/agents/architecture.md`, `GLOSSARY.md`, and the Fowler smell baseline.

### Clean mechanical checks

These backend checks came back clean:
- no relative imports
- no `os.environ` reads outside `core.config`
- no logging handler config outside `core.logs`
- `core` imports only `core`
- `speech` does not import `voice`
- `answers` imports neither `verifier` nor `tinyfish`
- `invocations` does not import `meetings`
- vendor SDKs are imported only in their adapters
- every `Settings` field has a reader

These frontend checks came back clean:
- no `fetch` outside `lib/api.ts`
- no React in `lib/`
- pages in `app/` only render

### Backend

| ID | Where | Sev | Evidence | Fix | Conf |
|---|---|---|---|---|---|
| S-B1 | `backend/app/voice/listening.py:25` | high | `from app.transcript.romanised import heard_language`. **Hard rule:** architecture.md says `voice` → `speech.model`, `transcript.model`, `transcript.agent_name`, `core`, `bridge` only. (verified) | Have the pipeline put the heard language on `SpeechHeard`. Otherwise add `transcript.romanised` to the allowed list in architecture.md. | high |
| S-B2 | `backend/app/answers/web.py:25`, `backend/app/verifier/web.py:22` (+ `domain_of`/`_domain`, `excluded`/`_excluded`, `_same_page`) | medium | `EXCLUDED_DOMAINS = (` is defined twice, along with the same domain helpers. (verified) | Give it one owner: have `tinyfish` always exclude these domains, or put them in a single shared module. | high |
| S-B3 | `backend/app/answers/web.py:123,140` | high | `return {f.replace(",", "").rstrip(".") for f in _FIGURE.findall(text)}`. Unlike `verifier/evidence.py:42 figures`, it does not canonicalise "6.50" vs "6.5" or native digits ("४०"). The weaker copy is the one guarding `private_safe_query`, so a figure from the call can leak into a web query if it is written another way. There are two more extractors: `answers/guardrails.py:43`, `export/numbers.py:55`. (verified) | Use one canonical `figures()` in a neutral module (`transcript` or `core`), used by the privacy check, the guardrails and the verifier. | high |
| S-B4 | `backend/app/answers/guardrails.py:39`, `backend/app/voice/speakable.py:14` | low | The same `_SENTENCE_END = re.compile(r"(?<=[.?!।॥…])...` is defined in both. | Keep one sentence splitter and reuse it. | high |
| S-B5 | `backend/app/sarvam/stt.py:49,300-317`, `backend/app/sarvam/tts.py:104,590-620` (+ `speech/model.py:25`) | medium | `_loop_seconds`, `_wait_for_pace`, `_RetryableError` and the backoff loop `timing.retry_backoff_s * 2**attempt` are copied between the two files. | Write one private pacing/retry helper in `sarvam/` and use it from both pools. | high |
| S-B6 | `backend/app/voice/answering.py:86,270`, `backend/app/voice/listening.py:53,110` | medium | `self._per_meeting = per_meeting or RateLimiter(...)`. This fallback is for tests only. If wiring ever forgets the limiter, it silently creates a second, unshared limit, which breaks ticket 34's "one `RateLimiter` each". `_MINUTE_S = 60.0` is also redefined in 5 modules. | Make `per_meeting`/`per_sender` required and drop the duplicated timing fields. Add `RateLimiter.per_minute(n)`. | high |
| S-B7 | `backend/app/materials/service.py:47` | low | `INDEXING_POLL_INTERVAL_S = defaults().indexing_poll_interval_s` has no reader in app or tests. (verified) Correction to the sub-agent: the `create_app(indexing_poll_interval_s=...)` parameter *is* used by `tests/api/conftest.py:67`. It is a test-only knob that duplicates a setting. | Delete the constant. Optionally have tests set the setting instead of the extra `create_app` parameter. | high |
| S-B8 | `backend/app/main.py:186-192` vs `backend/app/meetings/service.py:37` | medium | `if meeting.status in (MeetingStatus.ENDED, MeetingStatus.FAILED): return MeetingPhase.OVER` duplicates `meetings._OVER`. The composition root holds domain logic (`phase_of`, `voice_on`). | Expose `Meetings.phase_of` / `voice_on` and pass bound methods, as is already done for `web_checks_on`. | high |
| S-B9 | `backend/app/main.py:96` (`create_app`, ~262 lines), `:142` (`lifespan`, ~193 lines) | medium | Over-long functions, with late-filled listener lists, `lambda: voice_answers` and `_LateVoice` used to break cycles. The `SpeechPipeline` is built twice to vary `url` (122-127). `InvocationLimits.from_settings` is called twice (178, 266). `_require_production_settings` (448) validates settings outside `core.config`. | Split into `_build_voice`, `_build_verifier`, `_start_background`. Move the production checks into a `Settings` model validator. | high |
| S-B10 | `backend/app/voice/answering.py:298` | medium | `with contextlib.suppress(Exception): await self._pages.set_state(...)`. **Hard rule:** "Never swallow exceptions silently." (verified) | `except Exception: log.warning(..., exc_info=True)`. | high |
| S-B11 | `backend/app/answers/web.py:174-175` (also `invocations/chat.py:121`) | medium | `except Exception: log.info("Web pages for an answer didn't come in time; using the snippets")`. Every error, including programming bugs, is logged at info as a timeout, with no traceback. (verified) | Catch `TimeoutError` and the `WebSearchError` type. Let anything else propagate or log it with `exc_info`. | high |
| S-B12 | `backend/app/answers/engine.py:341,401` | low | `... if self._web else []` comes after `_may_use_web` has already checked `self._web`. The `self._voice_model is None` raise is unreachable, because `main` always passes a voice model. | Drop the redundant check and make `voice_model` required. | high |
| S-B13 | `recall/client.py:21`, `materials/keyterms.py:14`, `voice/answering.py:56`, `voice/listening.py:32`, `voice/interruptions.py:100` | medium | "CoCall" is defined five times (`AGENT_NAME`, `AGENT_KEYTERM`, `AGENT = Participant(...)`, `_AGENT_NAME = "cocall"`, and inside `_POLITE`). `listening.py:193` recognises the Agent by display name, so a participant actually named "CoCall" would be ignored. | Use one constant and one Agent `Participant` in `transcript.agent_name`, and recognise the Agent by `participant.key`. | high |
| S-B14 | `backend/app/voice/answering.py:374` | low | `self.p = parts` is used about 18 times (`self.p.pages`, `self.p.chat`). Mysterious Name. | Rename it to `self._parts`, or unpack the collaborators it needs. | high |
| S-B15 | `backend/app/answers/asks.py:61-227` | low | The ORM row, repository and service share one file, while every other module has `repository.py`. | Move the row and `AskRepository` to `answers/repository.py`. | medium |
| S-B16 | `backend/app/answers/asks.py:204`, `backend/app/verifier/repository.py:162` | low | `UUID(stored["material_id"]), stored["filename"]`, `stored.get("title") or ""`. JSONB is read as raw dicts, against the "Validate at every boundary ... never read as raw dicts" rule. | Add a small pydantic model per stored JSONB shape. | medium |
| S-B17 | `backend/app/speech/detection.py:31-32,324` | low | `_TRIGGER_WINDOW_FRAMES`, `_triggered()`. "Trigger" is an _Avoid_ term in GLOSSARY (for Wake Phrase/Invocation), but here it means VAD onset. | Rename to `_ONSET_WINDOW_FRAMES` / `_speech_began()`. | low |

### Frontend

| ID | Where | Sev | Evidence | Fix | Conf |
|---|---|---|---|---|---|
| S-F1 | `frontend/components/LiveTranscript.tsx:644` | high | `function useFollowLatest(count: number, enabled: boolean) {`. **Hard rule:** "React hooks go in `hooks/`". (verified) | Move it to `hooks/useFollowLatest.ts`. AskChat's scroll-follow (197-236) could share it. | high |
| S-F2 | `frontend/components/MeetingDetail.tsx:218` | medium | `const LIVE = new Set<Meeting["status"]>(["created", "joining", "in_call"]);` duplicates `isActive()` in `lib/meeting.ts:19`. (verified) | Use `isActive(meeting.status)` at :175 and delete `LIVE`. | high |
| S-F3 | `frontend/components/Meetings.tsx:15-40`, `frontend/components/MeetingsRail.tsx:32-50` | medium | `REFRESH_INTERVAL_MS = 5000` and the `setTimeout`+`setInterval`+`listMeetings()` loop are copied. Data loading belongs in `hooks/`. | Write one `hooks/useMeetings(onError)`. | high |
| S-F4 | `MeetingMaterials.tsx:73`, `ExportMenu.tsx:78`, `useAskConversation.ts:45,64`, `MeetingsRail.tsx:39`, `useApiErrors.ts:14` | medium | `if (failure instanceof SignedOutError) onSignedOut(failure); else setError(messageOf(failure))` is repeated. MeetingDetail passes the same handler as `onSignedOut` to some children and as `onError` to others, and the prop type `(error: SignedOutError) => void` is wrong. | Add one helper in `lib/api.ts` and use one prop name, `onError: (e: unknown) => void`. | high |
| S-F5 | `frontend/components/Citation.tsx:37-69`, `frontend/components/AnswerSources.tsx:312-341` | medium | `/^(page\|slide) /.test(location) ? \`Open ${location}\` : "Open the file"` plus the `materialFileUrl` link is duplicated. `MaterialPassage.quote` is optional, but no caller omits it. | Share one `OpenMaterialLink` and make `quote` required. | high |
| S-F6 | `frontend/components/LiveTranscript.tsx:189-193`, `frontend/components/MeetingDetail.tsx:295-299` | low | `[...new Set(utterances.flatMap((u) => (u.language ? [languageName(u.language)] : [])))]` appears character for character in both. | Add `languagesSpoken(utterances)` in `lib/transcript.ts`. | high |
| S-F7 | `frontend/components/MeetingStats.tsx:16-37` vs `frontend/lib/meeting.ts:26` | low | `${hours}h ${minutes % 60}m` produces "1h 5m", while `formatDuration` produces "1 h 5 min". Duplicated, and the outputs disagree. | Use one formatter in `lib/`. | high |
| S-F8 | `frontend/lib/meeting.ts:23,42`, plus 5 callers of bare `formatIst` | low | `TIME_ZONE_LABEL = "IST"` and an IST day-key live outside `lib/time.ts`. Some times show "IST" and some don't. | Move both into `lib/time.ts` and label times consistently. | high |
| S-F9 | `frontend/hooks/useCorrectionAlerts.ts`, `frontend/lib/corrections.ts:63,82`, `frontend/components/CorrectionsCard.tsx:255-279` | medium | `useCorrectionAlerts`, `desktopAlerts`, and the copy "Turn on desktop alerts". **Glossary:** Correction, _Avoid_ "alert". | Rename to `useCorrectionNotices`/`desktopNotifications` and change the copy. | high |
| S-F10 | `frontend/components/VoiceCard.tsx:40` | medium | `"Voice paused by the host's team."`. **Glossary:** the Owner is not the "host" (Host is the platform role and grants nothing). The same wording is in architecture.md:148 and the backend tile. | Change it to "Voice paused by the Owner or a Delegate", or record "host's team" as an accepted user-facing phrase in GLOSSARY. | medium |
| S-F11 | `frontend/hooks/useLiveTranscript.ts:53` | medium | `await freshSession().catch(() => undefined);`. **Hard rule:** never swallow silently. (verified) | Log it or route it to `onError`. If it is deliberate, add a one-line *why*. | medium |
| S-F12 | `AskChat.tsx:335-340`, `CorrectionsCard.tsx:64`, `LiveTranscript.tsx:659,663`, `lib/transcript.ts:90`, `hooks/useMediaQuery.ts:9,17` | low | `window.matchMedia?.(...)`, `scrollTo?.`, `scrollIntoView?.`, `row.animate?.` guard only against jsdom; `AgentShowcase.tsx:55` calls `matchMedia` directly. | Stub these in the test setup and call them plainly. | medium |
| S-F13 | `frontend/lib/api.ts:102-106` | low | An orphaned doc comment for `LiveMessageSchema` sits above `VoiceStateSchema`. | Move it onto `LiveMessageSchema` (:117). | high |
| S-F14 | `frontend/components/AskChat.tsx` (724 lines), `frontend/components/LiveTranscript.tsx` (665 lines) | medium | These components are over-long. `CopyButton` is defined privately in both (`AskChat.tsx:451`, `LiveTranscript.tsx:516`). | Extract `components/CopyButton.tsx`. Split AskChat into composer/conversation parts, and LiveTranscript's Verdict notes into `TranscriptVerdicts.tsx`. | high |
| S-F15 | `frontend/hooks/useCorrectionAlerts.ts:13,136,151` | low | `import { CorrectionToast } from "@/components/CorrectionToast"`: a hook renders a component (`createElement`), so the dependency points from `hooks/` to `components/`. | Return the announcements and let a component call `toast.custom`. | medium |
| S-F16 | `frontend/hooks/useMaterials.ts:17`, `frontend/lib/api.ts:115` | low | `INDEXING_POLL_MS` is exported only for a test. `VoiceSchema.muted` is parsed but never read (`VoiceCard.tsx:66` reads `.state`). | Un-export the constant and drop `muted` from the schema. | medium |

---

## Spec

Sources: `.scratch/mvp/spec.md`, `GLOSSARY.md`, `docs/adr/`, and tickets 11-37. Manual "ready-for-human" acceptance steps on real calls were not assessed.

These were checked and match the spec:
- **Audience boundary:** `Audience.MEETING` sees only Ready and Shareable Materials, and `search` re-checks every passage.
- **Citations:** limited to the ids really retrieved.
- **Keyterms:** limits of 50 terms and 64 characters.
- **Access:** Owner-only restore, Delegate rights on Materials.
- **Chat:** 480-character trim, Disclosure wording.
- **Trash:** 7-day expiry and the purge audit record.
- **Verifier gates:** decision thresholds 0.2 and 0.9; quote guards (NFKC, casefold, really-retrieved, on-page); dates for Contradicted; the `combined()` table.
- **Verifier coverage:** re-judging on Ready; the Agent's own Utterances are skipped.
- **Voice:** floor gate, duck/pause/backchannel/stop, mute stops the answer while chat continues, the "—" interrupted mark, the AI reminder once per meeting, and rate limiters shared between chat and voice.

### L1 / L2

| ID | Where | Sev | Ticket says | Code | Fix | Conf |
|---|---|---|---|---|---|---|
| P-L2-1 | `backend/app/materials/service.py:226-235`; reads at `backend/app/verifier/repository.py:96-101`, `backend/app/api/routes/verdicts.py:106`, `backend/app/answers/asks.py:117-129` | high | T24: "Right after a delete, no answer, Verdict, Ask or export can draw on the deleted Material." | A normal delete only does `withdraw` + `mark_deleted`. `on_purged` runs only at purge, so Verdicts (Corrections with quotes) and Ask citations of a Trashed Material are still served for up to 7 days. At purge, `forget_material` drops citations but keeps the Ask `answer` text. (verified: no deleted/trash filter on these reads) | Filter Findings and citations against live Material ids at read time (restore brings them back). At purge, also redact the Ask answers that rested on the Material. | high |
| P-L2-2 | `backend/app/materials/service.py:141-142` | medium | T22: toggling sharing "updates the `shareable` metadata on every one of the Material's documents." | `if material.sharing is sharing: return material`. After a failed re-ingest (the Material is FAILED, "Try again"), retrying the same toggle does nothing. | Return early only if the sharing matches *and* the state is not FAILED. | high |
| P-L2-3 | `backend/app/answers/engine.py:61-62,357-383` | medium | T23: "In-meeting answers name the Material and page in the chat text, within the chat limit." | Only the prompt asks for it. The code appends "(Web: …)" for web sources but nothing for cited Materials, and the guardrail can drop the sentence that names the source. | Append " (file, page N)" from `cited` when it is absent, and reserve room for it in `fit_chat`. | medium |
| P-L2-4 | `backend/app/materials/documents.py:84` | low | T22: "CSV: one document (`sheet = file name`)." | `return [Part("", _utf8(content), "text/csv")]`, so a CSV Citation has no location. | Use `Part(f"sheet {stem}", ...)`. | high |
| P-L2-5 | `frontend/lib/api.ts:320-326`, `frontend/components/Citation.tsx:63-64` | low | T23: a Citation "links to the original file at that page." | `slide 3` becomes `…/file#page=3` on a PPTX, where the fragment does nothing, but the link reads "Open slide 3". | Add `#page=` only for PDFs. For decks, label the link "Open the file". | high |
| P-L2-6 | `frontend/components/MeetingMaterials.tsx:282`, `frontend/components/MeetingSettings.tsx:307` | low | T24: "Delete permanently: skips the Trash and purges at once." | The backend supports `?permanently=true`, but the UI offers it only from `TrashList.tsx`. | Add "Delete permanently", with the stronger confirmation, to the first delete dialog. | high |
| P-L2-7 | `backend/app/answers/asks.py:1-5,92-134`, `backend/app/api/routes/asks.py:132-136` | low | T14: "each answer shows under its question for that browser session." | Asks are stored server-side per person, with passage text, plus a clear endpoint. This is scope creep beyond T14, and it widens what purge must clean (P-L2-1). | Record the decision in T14 or an ADR. | medium |
| P-L1-1 | `backend/app/core/config.py:101` | low | T11: "Past 30 s, a breath-length pause ends it." | `speech_long_utterance_s ... default=20.0` (architecture.md also says 20 s). | Update T11, or restore 30. | medium |

### L3 Verifier

| ID | Where | Sev | Ticket says | Code | Fix | Conf |
|---|---|---|---|---|---|---|
| P-L3-1 | `backend/app/verifier/web.py:204-206`, `backend/app/verifier/service.py:208-212`, `backend/app/core/config.py:165-167` | high | T28: "Hitting a limit (429 …, 402) is logged, and the Claim's web Finding becomes Unverifiable. Calls are never retried in a loop." | `except (ModelError, WebSearchError): log.warning("... it will be tried again"); return None`. The sweep then re-tries every 60 s for 6 h (`verifier_web_retry_window_s=21_600`). After the fetch allowance is spent, each round still spends a fast-model call and a TinyFish search per pending Claim. (verified) | Map 402/429 and local-allowance refusals to UNVERIFIABLE, and retry only outages (network, 5xx). Check the fetch allowance before the query and search. | high |
| P-L3-2 | `backend/app/verifier/web.py:113-125`, `backend/app/verifier/spotting.py:31` | medium | T28: "A deterministic check against the meeting's participant names and the Materials' client name drops any query that does." | Only participant names are checked, so the client's name can reach a web query (the ticket notes this as a known gap). | Record a client name per meeting (or pull organisation names from the Materials) and pass it to `is_private_safe`. | high |
| P-L3-3 | `backend/app/verifier/service.py:164-170` | medium | T26: "`not_checkable` Claims are stored but not judged." | `# Not checkable on the web still goes to the Materials ...`, and they are judged when specific or post-call. This deliberately contradicts T26. (verified) | Skip judging when `routing.kind is NOT_CHECKABLE`, or amend T26 and ADR 0011. | high |
| P-L3-4 | `frontend/hooks/useCorrectionAlerts.ts:216-219`, `frontend/lib/corrections.ts:77-78,93-96` | medium | Spec/ADR 0003: Corrections only "in the Companion Panel". | `new Notification("CoCall · Correction", { body: notificationBody(...) })`, plus toasts and an unread "(2)" title badge. No ticket asks for these. OS notifications can show a Correction on a shared screen. | Drop the OS notifications (or remove the Claim/Correction text from them), or write a ticket/ADR. | high |
| P-L3-5 | `frontend/components/LiveTranscript.tsx:294-297,366-385` | low | T18: "Supported Claims get a ✓ next to their Utterance, with the quote on hover." | `const supported = corrections.length === 0 ? verdicts.filter(...) : []`, so the ✓ is hidden when the line also has a Correction. The ✓ opens a Popover on click, not on hover. | Show ✓ alongside Corrections and use HoverCard/Tooltip for the quote. | high |
| P-L3-6 | `frontend/components/CorrectionsCard.tsx:213-247` | low | T18: the list shows "the Claim, what the Material says, and the quote with its Material's name." | It renders the claim, the correction and `citationLabel` only, without the quote. | Render each citation's `quote` (truncated). | medium |

### L4 Voice

| ID | Where | Sev | Ticket says | Code | Fix | Conf |
|---|---|---|---|---|---|---|
| P-L4-1 | `backend/app/voice/listening.py:236-239,265-272`, `backend/app/transcript/agent_name.py:4-7` | medium | Spec: the Agent speaks "only when someone has said the Wake Phrase"; T37: no false wake in an hour. | The Transcript drops Saaras's phantom trailing "CoCall." (`without_phantom_name`), but the listener "still hears every piece as Saaras wrote it". A phantom bare name opens the listening window, and that speaker's next sentence is answered aloud. | Apply the same phantom rule in `_heard` while IDLE. | medium |
| P-L4-2 | `backend/app/voice/answering.py:11-12`, `backend/app/voice/phrases.py:4`; no `VOICE_ACK_AFTER_S` in config | medium | T34: "If no audio has started `VOICE_ACK_AFTER_S` (default 1.2) after the question ended, the Agent says a short pre-synthesised filler". | `**No filler.** Nothing plays before the answer`. The filler was deliberately removed, so callers hear 2-4 s of silence. | Amend T34 (or ADR 0015) to record the removal, or restore the filler behind the setting. | high |
| P-L4-3 | `backend/app/sarvam/tts.py:4-9,35,194-197,644-655`, `backend/app/core/config.py:213-216` | medium | T32: the `bulbul:v4-flash` streaming websocket, "one voice per language, set in `VOICE_SPEAKERS`". | `SARVAM_CLONED_TTS_URL = ".../voices/clone/ws"`, and `VOICE_SPEAKER` overrides every language (`dict.fromkeys(speakers, ...)`). The cloned path drops `enable_preprocessing`/`temperature`. This is scope creep with no ticket. | Write a ticket/ADR for cloned voices and keep the required params, or remove it. | high |
| P-L4-4 | `backend/app/meetings/service.py:137-152`, `backend/app/recall/client.py:165-180` | medium | Spec: with voice on, "the Disclosure Notice also says how to ask aloud"; architecture: voice works only on the Sarvam path. | `voice_token = ... if voice else None` ignores `TRANSCRIPTION_SOURCE`. With Recall fallback, the meeting gets a web_4_core bot and the notice advertises "Hey CoCall", but nothing listens. (verified) | In `join`, force voice off (or refuse it) when transcription is Recall, and add a test. | high |
| P-L4-5 | `backend/app/voice/assets/page.html:51,54`, `backend/app/sarvam/tts.py:42-43` | low | T31: `VOICE_PAGE_BUFFER_MS` and `VOICE_DUCK_GAIN` are settings; T32: "`pace`/`temperature` from settings". | `Math.round(0.12 * SAMPLE_RATE)`, `const DUCK_GAIN = 0.3;`, and the TTS constants are hard-coded. | Add the settings and inject them, or amend T31 and T32. | high |
| P-L4-6 | `frontend/components/JoinForm.tsx:127-131`, `frontend/components/VoiceCard.tsx:34` | low | T36: "Lets anyone in the call ask CoCall aloud. Answers use only the Transcript and Shareable Materials." T35: a backchannel resumes the Agent. | The join copy follows the ADR 0015 amendment instead. VoiceCard says "Anyone who talks over CoCall stops it", but a backchannel resumes it. | Update T36's text and comment. Change the copy to "pauses or stops it". | high |
| P-L4-7 | `docs/agents/architecture.md:142` vs `backend/app/main.py:278`, `backend/app/voice/listening.py:104` | low | T34: per-sender limits are "shared with chat (one `RateLimiter` each)". | The code shares them (`per_sender=rates.per_sender`), but architecture.md says "spoken Invocations have their own per-sender limit". This is doc drift only. | Fix architecture.md:142 and T33's comment. | high |

---

**Summary.** Standards has 33 findings (17 backend, 16 frontend). The worst is S-B3: the web-query privacy check uses a weaker copy of figure extraction, so a figure from the call written differently can leak into a search. Close behind are S-B1 (the one dependency-direction breach) and S-F1 (a hook outside `hooks/`). Spec has 21 findings (8 L1/L2, 6 L3, 7 L4). The worst is P-L2-1: Trashed Materials stay visible in Verdicts and Asks for 7 days. P-L3-1 (TinyFish limits retried for 6 hours against T28) and P-L4-4 (voice advertised on the Recall fallback with nothing listening) follow.
