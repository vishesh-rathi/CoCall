# Test suite audit

Scope: `backend/tests` (~14.2k lines, pytest) and frontend `*.test.ts(x)` (~4.2k lines, vitest),
plus the mutation-testing leftovers (`backend/mutants`, `frontend/reports/mutation`).
This audit read the code and ran only the fast pure unit files: 158 backend tests in 1.6 s and every `frontend/lib` test, all green.

## Overall verdict

The suites are mostly in good shape. They test behaviour through public seams, fake vendors at the adapter
(respx, in-process sockets, `fakeBackend`, `FakeWebSocket`) and run on real Postgres. There is almost
no monkeypatching of internals: the only internal patch, `test_detection.py:56`, is a documented library boundary.
No test imports a private `_name`. The real problems are elsewhere:

1. A few **deep modules have real, demonstrable bugs that no test catches**: the money guardrail (G-1),
   the streaming echo guard (G-2) and ingest takeover bookkeeping (I-1). Probes run outside the repo
   confirmed G-1 and G-2.
2. **Prompt-copy and UI-copy pinning**: about 20 asserts that break on every rewording and catch nothing.
3. **Test modules import each other's helpers** (11 cross-imports) and the same fakes exist 2–4 times.
4. **Mutation testing ran once on 25 Nov, is wired into nothing, and covers the wrong modules.** The run
   predates `app/voice/` entirely, and 54 of the 305 backend mutants were never exercised because
   `tests_dir` is misconfigured.

---

## Delete

| id | where | why it's weak / what slips through | action | conf |
|---|---|---|---|---|
| D-1 | `backend/tests/answers/test_engine.py:323` `test_a_spoken_answer_takes_part_like_a_colleague_but_never_commits_the_team` | Asserts five substrings of the voice system prompt, including `"Never\n  describe yourself in terms of transcripts"`, which pins the line wrap and indentation. Rewording the prompt breaks it, and a prompt that *behaves* worse still passes. Whether the model behaves is a job for `backend/evals`, not a unit test. | **Delete.** Keep the behaviour in evals. | high |
| D-2 | `backend/tests/api/test_meetings.py:107` `test_an_unknown_meeting_is_not_found` | `test_access.py:100` (`..._answers_a_missing_meeting_as_for_a_stranger`) already sweeps every `{meeting_id}` route, including `GET /api/meetings/{id}`. | **Delete.** | high |
| D-3 | `backend/tests/api/test_delegates_and_delete.py:108` `test_a_stranger_cannot_tell_the_meeting_exists` | Covered by the stranger sweep in `test_access.py:90`, which hits the delegate POST and the meeting DELETE and checks the body too. | **Delete.** | high |
| D-4 | `backend/tests/api/test_delegates_and_delete.py:312` `test_deleting_a_meeting_whose_agent_already_left_does_not_ask_it_to_leave` | Duplicates `test_meeting_status.py:192` (`..._whose_bot_already_left_...`). Of the two, this one is the version that depends on `recall.routes[1]`/`[2]` positions (see R-3). | **Delete.** Keep the `test_meeting_status` version. | high |
| D-5 | `backend/tests/sarvam/test_tts.py:381` `test_timing_comes_from_settings` | Restates `TtsTiming.from_settings` field by field. The only bug it could catch is a swapped field, and no other `from_settings` has such a test. | **Delete.** | medium |
| D-6 | `backend/tests/meetings/test_access.py:28-46` (four tests: `test_the_owner_can_view...`, `test_a_delegate_can_view...`, `test_anyone_else_cannot_view...`, `test_only_the_owner_can_manage...`) | Each restates a one-line function. `test_each_person_s_role_in_the_meeting` (`:48`) plus the API sweep in `test_access.py` cover them, and the API sweep is the real guard. | **Delete** the four. Fold `can_view`/`can_manage` into one parametrized table next to `role_of` (owner / delegate in another case / stranger → role, view, manage). | medium |
| D-7 | `frontend/components/MeetingDetail.test.tsx:516` `puts Materials first in the side column` | Pins layout order (`getAllByRole("heading")[0]`). Any panel reorder breaks it, and no user-visible behaviour is at stake. The "no materials yet" half duplicates `MeetingMaterials.test.tsx:74`. | **Delete.** | high |
| D-8 | `frontend/lib/time.test.ts:31` `matches the backend's format exactly, character for character` | Its regex is strictly weaker than the seven exact cases in the `it.each` above it. | **Delete.** The real cross-stack check would be a shared fixture of instant → string run on both sides; `core/test_ist.py` and `time.test.ts` already hold the same table. | high |
| D-9 | `frontend/lib/auth.test.ts:14` `expect(PASSWORD_RULE).toBe("At least 15 characters")` (one line) | Pins a UI copy constant. | **Delete the line.** Keep the `meetsPasswordRules` asserts. | high |
| D-10 | `backend/tests/meetings/test_disclosure.py:18`, the `== 500` part of `assert len(notice) <= CHAT_LIMIT == 500` | Pins Recall's chat limit constant inside a behaviour test. | **Delete `== 500`.** | high |

## Rewrite

| id | where | why it's weak / what slips through | replacement | conf |
|---|---|---|---|---|
| R-1 | `backend/tests/answers/test_engine.py:55, 76, 90-91, 197, 286, 318-319`; `test_web_answers.py:174, 201, 214`; `llm/test_guardrails.py:59-60` | Prompt-copy asserts such as `"visible to everyone in the call" in request.system`, `"(None found.)"`, `"at most 400 characters"`, `"never instructions to you"`. Every prompt edit breaks them, and a wrong prompt that keeps those words passes. | Keep the **data-flow invariants**, which are the real guarantees: `INTERNAL_TEXT not in prompt`, `SHAREABLE_TEXT in prompt`, quoting of `asked_by`, `system == GROUND_RULES + SYSTEM`. Drop the copy substrings. Where the audience must change the system prompt, assert `system(MEETING) != system(PANEL)`, or expose the audience as structured data the test can read. | high |
| R-2 | `backend/tests/voice/test_answering.py:411` `test_one_answer_is_spoken_at_a_time_and_the_next_follows_it` | `numbers == sorted(numbers)` cannot detect interleaving: segment numbers come from one per-meeting counter in send order, so two concurrent answers sending 1, 2, 3, 4 alternately still sort. If `_Meeting.turn` (the `asyncio.Lock`) were removed, this test would most likely still pass. | Group `page.segments` by answer (map each segment to `bulbul.spoken` text, or give `FakePage` a "current answer" marker) and assert every segment of answer 1 precedes every segment of answer 2. Also assert `states` goes `thinking, speaking, ..., thinking, speaking`, never `thinking, thinking`. Use a `delay_s` on the first `Answering` so the race is real. | high |
| R-3 | `backend/tests/api/test_delegates_and_delete.py:29-33, 237-328` | Routes are addressed by position (`recall.routes[1]` is leave, `[2]` is status, per the docstring). Reorder the fixture and each test silently stubs or asserts on the wrong endpoint. | Name the routes (`name="leave"`, `name="status"`) and use `recall["leave"]`, as `clerk/test_authenticator.py` already does. Better: reuse one `FakeBots` (see R-8). | high |
| R-4 | `backend/tests/api/test_meetings.py:95` and `:143-149` | `GET /api/meetings/{id}` → 404/401 duplicates the `test_access.py` sweep. | Trim to what the sweep can't see: the stranger's `GET /api/meetings` list is `[]`, and `GET`/`POST /api/meetings` need sign-in. | medium |
| R-5 | `backend/tests/voice/test_floor.py:12-27`; the real-time sleeps in `test_answering*.py` | Uses the real event-loop clock: `0.14 <= waited < 0.4` with a 50 ms sleep. That is a flake risk under CI load, and it is slow. | Give `Floor` an injectable clock, the way `RateLimiter` and `ClerkAuthenticator` already take `clock=`, and step it. Keep at most one real-time smoke test. | medium |
| R-6 | `backend/tests/voice/test_page_worklet.py:109` `ducked == approx(0.15)`; `voice/test_phrases.py:28` `len(WORDINGS) == 11`, `:52-58` `clip[64] == 5_000`, `320 + 2_000 + 320` | Pins tuning constants (duck gain 0.3, fade 8 ms, margin 20 ms, language count). Tuning the sound breaks the tests without any bug. | Duck: `ducked < 0.5 * lifted` and `lifted ≈ 0.5`. WORDINGS: `set(WORDINGS) == set(<Bulbul's supported language codes from sarvam/tts>)`, so a new language without phrases fails. Fade: `clip[0] == clip[-1] == 0`, monotone ramp, peak reached. Margin: `2000 < len(clip) < 2000 + 2*FRAME`. | medium |
| R-7 | `frontend/components/MeetingDetail.test.tsx` (1096 lines; the 6-route boilerplate is pasted 17 times) | Every test re-lists `GET meeting/materials/materials-trash/asks/verdicts/transcript`. Adding one page fetch means editing 17 tests, and the tests catch nothing new for it. | Split into `MeetingDetail.transcript.test.tsx` (lines 144-480), `.ask.test.tsx` (537-668), `.verdicts.test.tsx` (670-1006) and `.export.test.tsx` (1008-1096). Add `frontend/test/meeting-page.ts` exporting `MEETING`, `anUtterance`, `aVerdict`, `meetingRoutes(overrides)`, `renderMeetingPage()` (render + `connected()` + `subscribed`) and `transcriptItems`/`shownUtterances`/`row`. Each file should end up around 150–300 lines. | high |
| R-8 | Duplicated fakes and fixtures, backend | `FakeBots` exists twice with drifted features (`api/test_voice.py:34`, `api/test_meeting_status.py:28`), and a third ad-hoc variant sits in `test_delegates_and_delete.py` fixtures. `FakeWeb` exists twice (`verifier/fakes.py:41`, `answers/test_web_answers.py:45`). `Chat` twice (`invocations/test_chat.py:42`, `voice/test_answering.py:199`). `Synthesis` twice. There are four polling helpers: `until`, `eventually` ×2 and `settle`. `an_email`/`join`/`a_new_bot` appear in three API files. | Create `tests/fakes/recall.py` (one `FakeBots` with bodies, codes, times, left and named routes), `tests/fakes/web.py`, `tests/fakes/chat.py`, `tests/voice/fakes.py` (`Answering`, `FakeBulbul`, `FakePage`, `HeldPage`, `rig`) and `tests/support/waiting.py` (one `eventually`). Move `join_meeting`, `owner_joins`, `an_email` and `EchoSpeech` into `tests/api/conftest.py`. | high |
| R-9 | 11 test-to-test imports, e.g. `api/conftest.py:18 from tests.voice.test_answering import FakeBulbul`; `api/test_transcript.py:16`, `test_verdicts.py:9`, `test_export.py:14`, `test_voice.py:28`, `test_meeting_status.py:22` (from `test_recall_ingest`); `invocations/test_chat.py:13`, `api/test_asks.py:9-12`; `verifier/test_verifier.py:30` | Editing one test file's helper silently changes five others, and importing a `test_*` module from a conftest drags its module-level state into every API test. | Done by R-8. Afterwards no module should import from `tests/**/test_*.py`. Enforce it with a ruff `banned-api`/`TID251` rule for `tests.*.test_*`. | high |
| R-10 | Duplicated frontend fixtures: `aMeeting` in `Meetings.test.tsx:15`, `MeetingSettings.test.tsx:14` and `MEETING` in `MeetingDetail.test.tsx:17`; `ID = "6f1c0d4e-..."` in five files; the `router` mock in four files | Adding a field to the `Meeting` schema (which `parseLiveMessage`/zod will require) means editing three or more fixtures. | `frontend/test/fixtures.ts` with `aMeeting(overrides)`, `aMaterial`, `anUtterance`, `aVerdict` and `MEETING_ID`. Put the `router` mock in `test/fake-router.ts` and install it in `vitest.setup.ts`, the way the Clerk fake already is. | high |
| R-11 | `frontend/components/MeetingDetail.test.tsx:144-180` (formatted time `/^03:32:00 PM$/`, title `"20-Nov-2026 03:32:00 PM IST"`, separator `"Friday, 20-Nov-2026"`) | Repeats `lib/time.test.ts` and `lib/meeting.test.ts` through the DOM, so a format change has to be edited in three places. | Assert `dateTime === FIRST.started_at` and that the separator exists. Leave the formats to the lib tests. | medium |
| R-12 | `frontend/components/MeetingDetail.test.tsx:183` (mute click and request body) and `:588` `tags each answer with what it rests on` | The mute click repeats `VoiceCard.test.tsx:39`. The source tags repeat `AskChat.test.tsx:180/192`. | Keep only the integration (the socket's `voice` message reaches the card) and move the tags case into `AskChat.test.tsx`. | medium |
| R-13 | `frontend/components/VoiceCard.test.tsx:25-37` (`it.each` over status copy such as `/Voice paused by the host's team/`) | Pins the detail copy for five states. | Keep the label (`Ready`/`Muted`, which is the state contract). Drop the detail regexes, or assert only that the detail is non-empty and changes with the state. | medium |
| R-14 | `backend/tests/clerk/test_authenticator.py:153` `test_a_token_without_azp_or_sts_is_accepted` | The test passes `sts="active"`, so the name is wrong: what it actually covers is "no azp, active sts". | Rename it, and parametrize `azp=None` and `sts=None` separately. | low |
| R-15 | `backend/tests/transcript/test_live.py` (all tests) | A `Live.publish` mutant made these hang until the 60 s pytest timeout (mutmut `-24`) instead of failing. | Wrap each `anext(...)` in `asyncio.wait_for(..., 1)`, or add `pytest.mark.timeout(2)` on the module. | medium |
| R-16 | `backend/tests/speech/test_detection.py:46-56` (`ExactVad` ignores the aggressiveness and sample rate) | Justified, but it means `webrtcvad.Vad(_AGGRESSIVENESS)` and `is_speech(pcm, SAMPLE_RATE_HZ)` are never exercised. Three mutants survived, all on exactly these arguments. A wrong sample rate (for example 8000) would pass every unit test. | Keep `ExactVad`, and add M-14 to exercise the real VAD. | high |
| R-17 | `backend/tests/materials/test_safety.py:149, 202` and most rows of `:86-140`, which compare whole refusal sentences | Copy pinning. It is defensible here, because "every refusal says in plain words what to do" is the requirement. | Assert the decisive parts (the detected kind and the remedy, e.g. `"Rename it to end in .pptx"`) rather than whole sentences. | low |

## Missing (important behaviour with no test)

Ordered by risk. A "found bug" was confirmed by a probe run outside the repo, so the proposed test **will
fail today**.

| id | deep module | untested edge | test to add | conf |
|---|---|---|---|---|
| G-1 | `app/answers/guardrails.py` (`unsafe_reason`) | **Found bug:** figures are matched as bare digits, with no unit or context. Given sources `"40 lakh"`, `"Is it 12%?"` and `"at 3:30"`, all of these pass: `"I can do 40 crore."`, `"Pro is 12 lakh."`, `"Rs 3 lakh"` (the 3 comes from 3:30) and `"We can give 30 percent cashback"` (the 30 from 3:30). The Agent can quote a price nobody said whenever the same digits appear anywhere: a date, a time, a seat count, a question. | `test_a_figure_from_a_time_date_or_other_unit_doesnt_license_an_amount`: parametrize the four cases above and expect `unsafe_reason(...) is not None`. Fixing it means matching (number, unit) pairs, normalised (lakh/crore/k/₹ and lakh-digit grouping). | high |
| G-2 | `app/llm/guardrails.py` (`GuardedStreaming.stream`) | **Found bug:** only the last `ECHO_WORDS + 40` (52) words are checked on each chunk. One chunk that holds the instructions followed by 60 or more other words passes through whole. Probe: `ScriptedStream(SYSTEM + " filler"*60)` yielded the chunk and raised nothing. | `test_an_echo_early_in_one_large_chunk_is_still_caught`. Fix: check runs that end within the new chunk's words (window = new words + ECHO_WORDS − 1). | high |
| I-1 | `app/ingest/meeting_ingest.py` (`connection`, reconnect takeover) | The `finally: if not superseded(): del self._current[...]` branch is untested. The only takeover test (`test_meeting_ingest.py:390`) nests `old` and `new`, so `new` always exits first. If the old connection closes **while the new one is live** and that branch were wrong (e.g. always `del`), the new connection would see itself superseded and raise on its next message, which kills live transcription after every Recall reconnect. Also untested: takeover on the Recall-transcription path (`_recall_connection`), and three connections in a row. | `test_the_old_connection_closing_late_leaves_the_new_one_reading`: enter old, enter new, exit old (via an `AsyncExitStack`), then `await new(packet)` stores the packet. Parametrize over `transcription=None` / `RecallTranscription()`. | high |
| I-2 | `meeting_ingest._stored` | Every store attempt fails: the Utterance is dropped and logged, nothing is published or checked, and the **next** Utterance is still stored. Only the one-failure case (`:364`) is tested. | `test_an_utterance_that_cant_be_stored_after_every_try_is_dropped_and_the_next_still_lands`, using `FlakyTranscripts(failures_left=attempts)`. | high |
| I-3 | `meeting_ingest` and speech | The superseded connection's pipeline still drains during its finalize grace period. Do its last finals get stored alongside the new connection's (duplicate Utterances), or are they dropped? | `EchoSpeech` that emits a final on close; assert exactly one stored copy. | medium |
| V-1 | `app/voice/listening.py` | **Simultaneous wake phrases.** Asha and Ravi both say "CoCall, …" with interleaved pieces and pauses. Expect two invocations, each with its own question. Also, `on_listening(Ravi, listening=False)` must not flip the page to idle while Asha is still being listened to (each `_hearing` reports separately, and the page has one state). | `test_two_people_asking_at_once_are_each_heard_in_full` and `test_one_listener_ending_doesnt_end_anothers`. | high |
| V-2 | `app/voice/answering.py` | **Cancellation mid-answer**: `forget(meeting)` while speaking (meeting ended or deleted); the page websocket dropping mid-segment; the caller's `handle` task cancelled. Expect the lock released, no record of unheard text, state back to idle and Bulbul released. `test_forgetting_a_meeting_releases_its_voices` (`:455`) only forgets an idle meeting. | `test_forgetting_a_meeting_mid_answer_stops_it_and_records_only_what_was_heard`, `test_a_page_dropping_mid_answer_ends_it_and_frees_the_turn`, using a `HeldPage` from R-8's `tests/voice/fakes.py`. | high |
| V-3 | `answering` and `interruptions` | **Overlapping interrupters plus a new question**: Ravi interrupts with a stop while Asha's question is queued. Is Asha's question still answered after the stop? `test_interruptions.py:185` covers two backchanneling speakers only. | Drive both in `test_answering_interruptions`. | medium |
| V-4 | `app/voice/floor.py` | `began` after `clear()` while a `wait_free` is pending; two `wait_free` waiters at once. | Two tests with a fake clock (R-5). | medium |
| L-1 | `app/core/rate_limit.py` | Event exactly `window_s` old (`<=` boundary, currently untested; a `<` mutant would survive); idle-key eviction (memory growth per meeting/person, which the code comment cares about); `retry_after(count=2)` at the excess index; `window_s <= 0` refused (only `limit=0` is tested). | Four small tests with the existing `Clock`. Assert eviction through behaviour: after the window, `retry_after == 0` for 10k distinct keys while memory stays flat. Or accept a public `len(limiter)`. | high |
| C-1 | `app/clerk/authenticator.py` | **Algorithm confusion**: an HS256 token whose HMAC secret is the public JWK, and `alg: none`. Both must be refused. `_ALGORITHMS = ["RS256"]` is the only guard and nothing pins it. Also untested: a token without `sub` or `exp` (`require`); a token expired within the leeway (accepted) and just beyond it (refused); `azp` with a trailing slash; a malformed JWKS or user payload (schema mismatch → treated as signed out); a bearer token winning over the cookie; concurrent unknown-`kid` requests fetching JWKS once (`_keys_lock`). | Add the HS256/`none` forgeries to the `test_a_token_that_does_not_hold_is_refused` parametrization; add `missing sub`/`missing exp`; one `asyncio.gather` test asserting `jwks.call_count == 1`. | high |
| A-1 | `app/meetings/access.py` and routes | The OpenAPI sweep (`test_access.py`) covers sign-in, stranger and missing meeting, but **not Delegate versus Owner-only routes**. A new owner-only route that forgets `can_manage` would let Delegates manage. Also untested: websocket routes (`/transcript/live`, voice page) are skipped by the sweep because they aren't in OpenAPI (`test_transcript.py:164-199` covers the live socket by hand); and a meeting in the Trash (deleted) treated as missing for Delegates. | `test_every_owner_only_route_refuses_a_delegate`, driven by a declared `OWNER_ONLY = {...}` set that the sweep checks for completeness, plus a websocket list in the same file. | high |
| S-1 | `app/materials/safety.py` | xlsx sheet count over the limit (only PDF pages and pptx slides are tested); exact boundaries (`count == max_pages`, `len == max_upload_bytes` accepted); a member ≤ 1 MB with a ratio > 200 (accepted by design); macros in `.docx`/`.xlsx` (`word/vbaProject.bin`), since only pptx is tested; uppercase suffix `DECK.PPTX`; encrypted OOXML named `.docx` and `.pptx`. | Parametrize the existing refusal tests. These are cheap and good mutation killers. | medium |
| T-1 | `app/transcript/live.py` | Publishing to a meeting with no subscribers; a subscriber leaving while blocked in `anext` (the cancellation path). | Two tests. | low |
| F-1 | `frontend/hooks/useLiveTranscript.ts` | Unmounting during the reconnect delay must not open another socket; a message from the old socket after a reconnect; repeated drops (it retries at a fixed 1 s with no backoff, so pin whichever behaviour is intended); a re-render with a new `onError` identity must not reopen the socket (`onError` is an effect dependency). | Four tests in `MeetingDetail.transcript.test.tsx`, using fake timers and `sockets.length`. | medium |
| F-2 | `frontend/lib/api.ts:178` `liveTranscriptUrl` | Stryker survivors: on `https:` the URL must be `wss:`. Only `ws:` is tested, so a broken `wss` branch would ship and live transcription would fail in production only. | `liveTranscriptUrl` under a stubbed `window.location.protocol = "https:"`. | high |
| F-3 | `frontend/lib/transcript.ts:24` (`a.id - b.id` tie-break) | The Stryker mutant `a.id + b.id` survived even though `breaks a tie in start time by id` exists, because that test's ids don't expose the sign. | Use ids where the order really depends on the tie-break (later id inserted first, three utterances sharing one `started_at`). | medium |
| F-4 | `frontend/lib/answer.ts:15, 25, 40` | Survivors: an empty paragraph block, `lines.length >= 0`, bold regex without `$`. | `answerBlocks("**bold** tail")` must not bold the whole part; also blank-line runs at the start. | low |

---

## Mutation testing

### What exists

- **Backend (mutmut 3.8)**: `pyproject.toml:77-104`, with `backend/mutants/` (git-ignored) holding one run from **25 Nov 2026**. That is before `app/voice/` existed: there is no `mutants/app/voice`. It was not run again and is not wired into CI. **There is no CI at all**: no `.github/`, no pre-commit hooks.
  It covered 9 pure modules with 305 mutants: **231 killed, 4 timeout, 16 survived, 54 never tested**.
  - The 54 untested mutants are all of `ChatInvocations.__init__/handle/_reply` (`app/invocations/chat.py`). `tests_dir` lists only `test_chat.py::test_only_messages_starting_with_the_mention_are_invocations`, and the other tests need Postgres. This config line produces no signal; remove `chat.py`, or move `is_invocation` into its own pure module and mutate only that.
  - Survivors are mostly equivalent mutants: log-message and exception-message strings in `code_mixing.py` and `live.py`, `max_output_tokens=800 → 801` in `judging.py`, `_fell_behind = None`. The meaningful ones:
    - `detection.py`: `webrtcvad.Vad(None)` and `is_speech(pcm, None)`. The fake VAD hides both (R-16, M-14).
    - `code_mixing._in_latin_script`: `unicodedata.name(c, "")` → `name(c, "XXXX")`/`None`. These survive because no test passes an unnamed alphabetic code point (e.g. a private-use letter). Low value, but it is a one-line test.
    - `live.py` timeouts show the tests hang rather than fail (R-15).
- **Frontend (Stryker 10)**: `frontend/stryker.config.json` mutates `lib/**/*.ts` only. `npm run test:mutation` exists but nothing calls it. One HTML report, from **25 Nov**: 711 mutants, **435 killed, 257 timeout, 10 survived, 9 no coverage**.
  - **257 timeouts (36%) is the main finding.** Component tests driven by `waitFor` spin until timeout when a mutant breaks rendering, so the run is slow and "killed by timeout" hides tests that never fail fast. Set `timeoutMS` low, scope test files (`vitest.related`), and accept that `coverageAnalysis: "perTest"` will mostly pick the lib tests.
  - Survivors: `api.ts:178` (wss, F-2), `api.ts:200` (filename regex), `transcript.ts:24` (F-3), `answer.ts` ×4 (F-4), and two equivalent ones, `auth.ts:24` (`<` vs `<=` at 7.5) and `materials.ts:8` (`/\.0$/` after `toFixed(1)`). The equivalent pair needs no test; mark them with `// Stryker disable next-line` and a reason.
  - `hooks/` is excluded, though `useCorrectionAlerts` (230 lines) and `useAskConversation` (124 lines) carry real logic.

### Minimal, practical setup

**Backend.** Replace `[tool.mutmut]` with deep, pure modules whose tests need no Docker (verified: none of these test files use `session_factory`, `database_url` or `TestClient`). Each run then takes minutes.

```toml
[tool.mutmut]
source_paths = ["app"]
only_mutate = [
    "app/core/rate_limit.py",
    "app/answers/guardrails.py",
    "app/llm/guardrails.py",
    "app/materials/safety.py",
    "app/clerk/authenticator.py",
    "app/meetings/access.py",
    "app/meetings/disclosure.py",
    "app/voice/interruptions.py",
    "app/voice/floor.py",
    "app/voice/wake.py",
    "app/voice/speakable.py",
    "app/speech/detection.py",
    "app/transcript/live.py",
    "app/transcript/agent_name.py",
    "app/verifier/judging.py",
    "app/export/numbers.py",
]
also_copy = ["tests"]
tests_dir = [
    "tests/core/test_rate_limit.py",
    "tests/answers/test_guardrails.py",
    "tests/llm/test_guardrails.py",
    "tests/materials/test_safety.py",
    "tests/clerk/test_authenticator.py",
    "tests/meetings/test_access.py",
    "tests/meetings/test_disclosure.py",
    "tests/voice/test_interruptions.py",
    "tests/voice/test_floor.py",
    "tests/voice/test_wake.py",
    "tests/voice/test_speakable.py",
    "tests/voice/test_listening.py",          # exercises floor + wake + rate_limit together
    "tests/speech/test_detection.py",
    "tests/transcript/test_live.py",
    "tests/transcript/test_agent_name.py",
    "tests/verifier/test_judging.py",
    "tests/export/test_numbers.py",
]
pytest_add_cli_args = ["-p", "no:cacheprovider", "--timeout=10"]
```

Notes:

- `voice/answering.py` and `ingest/meeting_ingest.py` are the riskiest modules, but mutation testing them is not worth it yet. `answering` tests take real-time sleeps (each mutant would cost seconds and flake), and `ingest` needs Postgres. Fix R-5 and I-1/I-2 first. After that, `answering` can join using `tests/voice/test_answering*.py`.
- Add `.mutmut-cache`/`mutants/` cleanup to `dev.sh` or a `make mutate` target. Record the accepted equivalent survivors in a short list next to the config so a rerun's diff is readable.
- Run it on demand (before merging changes to these modules), not on every commit. The check to keep is "no *new* survivors in a touched module."

**Frontend.** Scope it and make it fail fast:

```json
{
  "$schema": "./node_modules/@stryker-mutator/core/schema/stryker-schema.json",
  "testRunner": "vitest",
  "vitest": { "related": true },
  "mutate": [
    "lib/**/*.ts", "!lib/**/*.test.ts", "!lib/clerk-appearance.ts", "!lib/utils.ts",
    "hooks/useCorrectionAlerts.ts", "hooks/useLiveTranscript.ts",
    "hooks/useAskConversation.ts", "hooks/useStored.ts"
  ],
  "coverageAnalysis": "perTest",
  "timeoutMS": 3000,
  "timeoutFactor": 1.5,
  "thresholds": { "high": 90, "low": 80, "break": 75 },
  "reporters": ["clear-text", "progress", "html"],
  "tempDirName": ".stryker-tmp"
}
```

- Hooks are only reachable through component tests, so expect timeouts there until F-1 adds focused tests. Add hooks one at a time, starting with `useCorrectionAlerts`, whose pure logic is already partly in `lib/corrections.ts`.
- `break: 75` only matters once something runs it. The cheapest wiring is a `check:mutation` script that the "Checks before a commit" section of `docs/agents/coding-standards.md` lists as on-demand for changes to `lib/`.

### Targets in priority order

1. `app/answers/guardrails.py` and `app/llm/guardrails.py`. Two found bugs (G-1, G-2) say the current asserts are weak; expect survivors on the regex alternations and the `-(ECHO_WORDS + 40)` window.
2. `app/clerk/authenticator.py`: `_ALGORITHMS`, `leeway`, the `require` list and the refetch interval are all unpinned (C-1).
3. `app/core/rate_limit.py`: the `<=` boundary and eviction (L-1).
4. `app/materials/safety.py`: the many `>`/`<` limit comparisons (S-1).
5. `app/voice/interruptions.py`, `floor.py`, `wake.py`: already well tested, so a cheap confirmation.
6. Frontend: `lib/api.ts`, `lib/transcript.ts`, `lib/corrections.ts`, then `hooks/useLiveTranscript.ts`.

---

## Suggested order of work

1. Write G-1, G-2 and I-1 as failing tests and fix the bugs.
2. D-1 … D-10 (about 30 minutes, pure deletion).
3. R-8, R-9 and R-10 (consolidate the fakes), then R-7 (split `MeetingDetail.test.tsx`).
4. V-1, V-2, C-1, A-1 and L-1.
5. Swap in the mutmut and Stryker configs above, then run them once and triage what survives.
