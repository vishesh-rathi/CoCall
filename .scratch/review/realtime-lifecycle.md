# Bug hunt: realtime path and resource lifecycle

Scope: `backend/app/main.py`, `core/` (db, rate_limit, logs, config), `ingest/`, `speech/`, `sarvam/`
(stt, tts, transliteration), `recall/`, `voice/`, `transcript/live.py` + `repository.py`,
`api/routes/ingest.py` + `voice.py`, `meetings/service.py`. Read-only review; every finding was
traced through the code. Anything not fully confirmed is marked **suspected**, with what would confirm it.

Severity: High = leaks/wrong behaviour in normal use with no recovery short of a restart;
Medium = wrong behaviour under realistic concurrency or failure; Low = narrow window, logging, hardening.

---

## High

### RL-01: Deleting a meeting mid-call never runs `on_over`; its Bulbul streams stay warm forever
- **Where:** `app/meetings/service.py:191-205` (`delete`), `app/meetings/repository.py:155-160` (`active` filters `_present`), `app/main.py:312-317` (`voice_over`), `app/sarvam/tts.py:420-436` (`_watch` pings), `566-582` (`_refill` reopens)
- **Scenario:** A voice meeting is in call, so the page reported `ready` and `TtsPool.keep_warm` opened 2 Bulbul sockets. The Owner deletes the meeting (Trash, or `?permanently=true`). `delete` asks the bot to leave and calls `mark_deleted`/`_purge`, but never calls `on_over`. From then on `active()` leaves out deleted rows, so `follow_agents` never sees the bot `LEFT`, and `on_over` never fires (unless the meeting is later restored). `voice_over` (`listening.forget`, `voice_pages.forget`, `voice_answers.forget` → `tts.release`) never runs. The two warm `TtsStream`s ping Sarvam every `SARVAM_TTS_KEEPALIVE_S`, so Sarvam never closes them as idle. If Sarvam does close one, `_stream_closed` → `_refill_soon` opens a new one. They live until the process restarts. `VoiceAnswers._meetings`, `_muted`, `VoiceListening._floors` and `VoicePages._states` entries leak with them. The meeting row also stays `in_call` (`judge_remaining` doesn't run either, which doesn't matter for a deleted meeting).
- **Evidence:**
  ```python
  if meeting.deleted_at is None:
      await self._send_agent_away(meeting)
  if permanently:
      await self._purge(meeting, by=user.email)
      return
  await self._contents.withdraw_meeting(meeting_id)
  await self._repository.mark_deleted(meeting_id, by=user.email)
  ```
  `query = _present(select(_MeetingRow)).where(_MeetingRow.status.in_(_ACTIVE), ...)`
- **Fix:** In `delete` (and `_purge`), once the agent has been sent away, call `self._on_over(meeting_id)`, or a separate `on_gone` that runs only the in-process cleanup (`voice_over`), not `judge_remaining`. Better still, give `TtsPool` a TTL so a meeting's warm streams are released if nobody leases them for N minutes. That is a backstop for every path that misses `release`.
- **Confidence:** High.

### RL-02: Warm TTS streams and per-meeting voice state come back after `forget` and are never released
- **Where:** `app/voice/answering.py:275-301` (`handle`: no over/gone check, `self._meetings.setdefault`), `356-360` (`forget`), `344-350` (`on_report("ready")` → `keep_warm`), `app/sarvam/tts.py:484-499, 531-541` (`keep_warm`/`stream` → `_meeting()` re-creates the entry and refills), `516-526` (`release` pops it once)
- **Scenario:** `forget(meeting_id)` → `tts.release` pops `TtsPool._meetings[meeting_id]`. Any later `tts.stream(meeting_id, …)` or `keep_warm(meeting_id, …)` calls `_meeting()`, which creates a new `_Meeting` and starts `_refill` (2 sockets). Nothing calls `release` again, so they are pinged forever. RL-01 explains why. Ways this happens:
  1. A second Invocation waiting on `meeting.turn` (up to `VOICE_QUEUE_MAX_S`) gets the lock after `on_over`, and `_Answer._speak` → `tts.stream(...)`.
  2. The ingest connection's finalize grace (`INGEST_FINALIZE_GRACE_S`, 15 s) still delivers the last pieces after the poll marked the meeting over. A question there becomes a `VoiceInvocation` → `handle` → `_meetings.setdefault(...)` → `tts.stream(...)`.

  The `_Answer.run` `finally` → `pages.set_state` also re-adds `VoicePages._states[meeting_id]`, and `self._floor(meeting_id)` re-adds `VoiceListening._floors[meeting_id]`.
- **Evidence:** `meeting = self._meetings.setdefault(meeting_id, _MeetingVoice())` (no gate); `tts.py` `_meeting`: `if meeting is None: meeting = self._meetings[meeting_id] = _Meeting(voice)` … `self._refill_soon(meeting_id)`.
- **Fix:** Keep a set of finished meetings in `VoiceAnswers` (and `TtsPool`): `forget` adds to it, and `handle`, `on_report`, `keep_warm` and `stream` refuse a finished meeting (`stream` opens a one-off stream that is closed on exit, never pooled). Or check `phase_of(meeting_id)` in `handle` after acquiring the turn. The TTL backstop from RL-01 also covers this.
- **Confidence:** High for the mechanism. Medium for how often it happens: it needs an Invocation in roughly the last 20 s of a call.

---

## Medium

### RL-03: Voice cleanup waits behind the post-call Verifier pass
- **Where:** `app/main.py:317` (`over_listeners.extend([verifier.judge_remaining, voice_over])`), `380-388` (`_over` awaits each listener in turn), `app/verifier/service.py:178-182`
- **Scenario:** `_over` runs `judge_remaining` first. It runs under `async with self._pass(meeting_id)`, which waits if `sweep` holds the pass, and then rejudges every waiting Claim one at a time (retrieval + model + maybe a web lookup each). For a long meeting this takes minutes. Only then does `voice_over` close the Bulbul sockets, drop the floors and the page state. During that time the warm streams keep pinging and count against Sarvam's connection limit (see RL-07).
- **Fix:** Run the over-listeners concurrently (a small task group, each one contained), or put `voice_over` first. It is fast and in-process.
- **Confidence:** High.

### RL-04: A second person who says the Wake Phrase at the same time is almost always dropped silently
- **Where:** `app/voice/answering.py:282-291`
- **Scenario:** A and B both ask "CoCall, …" within a few seconds. Both pass the per-sender limit, and in `handle` both pass the per-meeting `try_acquire`, which uses up a token. A takes `meeting.turn`. B waits `asyncio.wait_for(meeting.turn.acquire(), queue_max_s)` with `VOICE_QUEUE_MAX_S = 20 s`. A's turn includes model latency, waiting for the floor (B must stop talking too), speaking up to `VOICE_ANSWER_MAX_CHARS = 400` characters (≈ 20-30 s of Bulbul speech), `_wait_until_heard`, and on the meeting's first answer the disclaimer. That is usually more than 20 s, so B gets `"Dropped a spoken Invocation … queued too long"` at WARNING. Nothing is said or posted to B, and B's rate tokens are spent. (If B asks *while* A's answer is playing, the interruption stops A and B is answered. That case works. The failure is two questions before the answer starts.)
- **Fix:** When the queue times out, answer in chat (as the floor-taken path does: `ANSWERED_IN_CHAT`), or start the queue timeout only once the previous answer starts speaking. Only take the per-meeting token once the turn is acquired.
- **Confidence:** High (follows from the configured defaults; the exact answer lengths vary).

### RL-05: Ingest reconnection clears the shared Floor while the new connection's speakers are talking
- **Where:** `app/speech/pipeline.py:203-205` (`finally: listener.stop()`), `app/voice/listening.py:113-119, 219-223` (one `Floor` per meeting, shared by every `MeetingListener`), `app/voice/floor.py:44-49`, `app/ingest/meeting_ingest.py:118-121, 201-212`
- **Scenario:** Recall reconnects. The new connection becomes `_current` and starts a second `transcribe` with a new `MeetingListener` on the **same** `Floor`. The old connection's pipeline then drains for up to the 15 s grace. Its speakers' final `cut()` emits `SpeechEnded`/`SpeechPaused` → `floor.paused(key)`, and its `transcribe` `finally` → `listener.stop()` → `floor.clear()`. Both remove participant keys that the new pipeline has just marked as speaking. The floor then reads "free" while someone is talking, so `wait_free` passes and the Agent starts an answer over them. The new pipeline's later `SpeakingPaused` for that key is ignored because the key is no longer in the set.
- **Fix:** Give the Floor a per-listener (per-connection) owner: count `began` per (listener, key), and have `clear()` remove only that listener's keys. Or call `stop()` → `clear()` only when the listener is still the meeting's newest.
- **Confidence:** High for the mechanism. Medium for impact (needs a reconnect while someone speaks).

### RL-06: Floor stays "held" after a speaker task fails (and while Sarvam is slow), so every answer goes to chat
- **Where:** `app/speech/pipeline.py:401-411` (`run_contained`), `508-521` (`_tell_later`/`_tell_heard` hold signals behind pending pieces)
- **Scenario A:** a participant's `_Speaker` has told `SpeakingBegan` (the floor adds them), then fails with any non-auth exception. `run_contained` logs it, sets `failed` and aborts streams, and their `_to_tell` queue (holding the `SpeakingPaused`) is dropped. The Floor keeps that key until the participant speaks again and a fresh speaker sends began/paused. Until then `Floor.held` is true, every answer's `wait_free` times out after `VOICE_FLOOR_WAIT_S`, and the answer goes to chat with "(answered here so I don't talk over anyone)".
- **Scenario B (by design, but its effect is large):** `SpeakingPaused` waits behind any of that speaker's pieces still awaiting Sarvam's final. That can take up to `SARVAM_FINAL_TIMEOUT_S` (20 s), and up to twice that with the replay. One slow stream holds the floor for the whole meeting.
- **Fix:** In `run_contained`'s failure path, tell the listener `SpeakingPaused(meeting, participant, now)` (or `floor.paused(key)`) before dropping the speaker. Consider telling floor-only pauses at once and ordering only the listener's question logic behind texts.
- **Confidence:** A: high for the mechanism, but it needs a speaker crash. B: high.

### RL-07: Sarvam stream capacity at 5-20 meetings: idle streams are released late, and TTS sockets may count against the same limit (part suspected)
- **Where:** `app/speech/pipeline.py:448-466` (`_idle_timeout`), `694-709` (`_maintain_stream`), `app/sarvam/stt.py:266-298` (pool of `SARVAM_MAX_CONCURRENT_STREAMS = 20`, process-wide), `app/sarvam/tts.py:457-459` (2 warm Bulbul sockets per voice meeting)
- **Scenario (confirmed):** An idle speaker with a warm stream computes its wait as `keepalive_s` (20 s). It adds `contended_idle_s` (5 s) only if the pool was already contended *when it started waiting*. Nothing wakes idle speakers when someone else starts waiting. For a participant who is muted (no packets arriving), the stream is given up only after their next timeout, up to 20 s. The waiting speaker sits in `pool.open` meanwhile, its audio backlogs, and its Wake Phrase detection (and that meeting's floor signals) are delayed by the same amount. Every `pool.open` while full also logs a WARNING (`stt.py:276-277`), which floods the log under sustained contention.
- **Scenario (suspected):** `SARVAM_MAX_CONCURRENT_STREAMS` documents "the Sarvam plan's concurrent websocket limit". If Bulbul TTS sockets count against the same account limit, then 5 voice meetings (10 warm TTS sockets) leave about 10 STT streams before Sarvam rejects opens. The STT pool would still think it has 20, so it would retry with backoff and finally drop pieces. To confirm: check Sarvam's concurrency docs or the account dashboard for whether STT and TTS websockets share one limit.
- **Fix:** Have the pool signal contention (an `asyncio.Event` that idle speakers also wait on, or keep a list of idle holders and ask the longest-idle to close). Log "pool at limit" once per contention episode. If the limit is shared, give the TTS pool's sockets a slice of the same budget.
- **Confidence:** Medium (confirmed part), suspected (shared limit).

### RL-08: A DB error for one meeting cancels the whole status round and can lose `on_over`
- **Where:** `app/meetings/service.py:277-305`
- **Scenario:** `_follow_agent` catches errors only from `bot_phase`. `call_started`, `agent_left` and `agent_failed` are DB writes, and if one raises (Neon hiccup, pool timeout) the exception escapes into the round's `anyio` task group. That cancels every other meeting's check in that round (all are logged as one ExceptionGroup). Worse: a sibling cancelled while awaiting its own `agent_left` UPDATE can have committed on the server before the client saw the result. That meeting is then `ended`, but `_on_over` never runs, and the next round's `active()` no longer returns it. The voice cleanup is lost, which leads to the RL-01-style leak. **Suspected** for the lost-`on_over` window: whether SQLAlchemy/asyncpg can commit-then-cancel needs a fault-injection test that cancels inside `session.begin()` exit.
- **Fix:** Wrap the whole body of `_follow_agent` in `try/except Exception: log.warning(...)`, so one meeting's failure is contained. Make `on_over` reconcilable: on each round, also run in-process cleanup for meetings that are over but still have voice state in memory.
- **Confidence:** High (whole round cancelled), suspected (lost `on_over`).

### RL-09: One unbounded Verifier task per Utterance; the backlog grows with meeting count (suspected)
- **Where:** `app/ingest/meeting_ingest.py:146-147, 244-254` (`_in_background(self.check, stored)` for every Utterance), `app/verifier/service.py:126-133` (`async with self._capacity`, `VERIFIER_MAX_CONCURRENT_CHECKS = 8`)
- **Scenario:** Every stored Utterance starts a background task right away. Each runs two DB reads, then waits on an 8-slot semaphore shared by the whole process. At 20 meetings × ~10-20 Utterances/min, arrivals can outpace 8 concurrent gate+spot+judge chains. Waiting tasks pile up without limit, and Verdicts arrive minutes late. To confirm: measure the time `check` holds a slot on real meetings (log the wait time before `_capacity`).
- **Fix:** Use a bounded per-meeting queue that drops the oldest unchecked Utterances (or moves them to the post-call pass) when it is over capacity, and log the queue depth.
- **Confidence:** Suspected (depends on model latency).

---

## Low

### RL-10: Backlog overflow is logged once per speaker, then audio is dropped silently
- **Where:** `app/speech/pipeline.py:368-382`, `716-726`
- **Scenario:** While a speaker waits for Sarvam (RL-07), audio over `INGEST_SPEAKER_BACKLOG_S` is dropped. The warning fires only when `_dropped_bytes == 0`, i.e. once for the whole life of that `_Speaker`. Later drops (even minutes of speech) leave no trace, and `_report_untranscribed` and the meeting's billing report never mention dropped audio.
- **Fix:** Log once per overflow episode with seconds dropped, and add the total dropped seconds to the end-of-audio report and `MeetingSpeechReport`.
- **Confidence:** High.

### RL-11: Sarvam STT failures that aren't the API key: per-piece noise, no clear alarm, and a reconnect loop on auth
- **Where:** `app/sarvam/stt.py:364-369` (`_from_http_status`), `app/speech/pipeline.py:567-571`, `app/ingest/meeting_ingest.py:191-193, 213-214`, `app/api/routes/ingest.py:42-47`
- **Scenario:** STT 402 (out of credits) or any other non-retryable refusal maps to `SarvamRejectedError`. Each piece then logs "Dropping part of an Utterance" at ERROR and the meeting is transcribed as nothing, with no single "OUT OF CREDITS" alarm like TTS has (`tts.py:304, 694`). On `SarvamAuthError` the pipeline dies with an `ExceptionGroup` (it is raised inside `asyncio.TaskGroup`). The next message's `transcribing.result()` re-raises it out of the route uncaught, so it is logged again by `_sarvam_connection` and a third time by uvicorn. Recall reconnects, and every reconnection repeats this. **Suspected** that Sarvam's STT handshake returns 402 for credits; confirm against the docs.
- **Fix:** Map 402 to a distinct error that is logged once per meeting at ERROR. On auth or credit failure, close the ingest socket with a clear log line and stop retrying for that meeting.
- **Confidence:** High (mapping and logging), suspected (402 on STT).

### RL-12: `RateLimiter` never forgets keys it isn't asked about again
- **Where:** `app/core/rate_limit.py:47-54`
- **Scenario:** Stale keys are removed only inside `_recent(key)`, i.e. when the *same* key is used again. Per-sender keys `(meeting_id, participant_key)` and per-meeting keys of finished meetings stay in `_events` forever (≤ limit timestamps each). The comment "Forget idle keys, so one per meeting or person doesn't accumulate forever" doesn't hold. Slow growth in a long-running process.
- **Fix:** Every N calls, sweep and drop keys whose newest event is older than the window.
- **Confidence:** High (low impact).

### RL-13: Ingest handler can hang forever in `chunks.put` if the pipeline dies while the queue is full (suspected)
- **Where:** `app/ingest/meeting_ingest.py:188-199`
- **Scenario:** `handle` checks `transcribing.done()` and then `await chunks.put(chunk)` on a bounded queue (`INGEST_QUEUE_CHUNKS`). If the pipeline task ends while the handler is already blocked in `put` on a full queue, nothing ever drains it. The handler never reads the socket again, the `finally` (grace, `_current` cleanup) never runs, and the coroutine leaks. The queue fills only while `transcribe` is stalled before its loop (`await self._listener(...)`, a DB read). **Suspected:** needs the pipeline to fail in that window; confirm with a test that blocks `voice_on` and then raises.
- **Fix:** Race the put against the pipeline: `await asyncio.wait({put_task, transcribing}, return_when=FIRST_COMPLETED)`, or use `put_nowait` and handle `QueueFull` explicitly.
- **Confidence:** Suspected.

### RL-14: An exception in a Sarvam final's callback releases the pool slot but leaves the socket open (suspected)
- **Where:** `app/sarvam/stt.py:214-223`, `app/speech/pipeline.py:621-627, 699-700`
- **Scenario:** `_read` catches only `ConnectionClosed`. If `on_final` (→ `_Speaker._on_final` → `_publish_if_complete` → `Utterance(...)`/`text_and_language`) raises, the reader task ends with that exception. The `finally` → `_on_closed` releases the semaphore slot, but `self._ws` is never closed. `closed` is now true, so `end()` returns early and `_maintain_stream` just drops the reference. The pool's count then undercounts the real Sarvam sockets until Sarvam's 60 s idle close, and the task's exception is never retrieved. **Suspected:** no input that makes `_on_final` raise was found.
- **Fix:** In `_read`, catch `Exception` around `_handle`, log it, and `self._ws.transport.abort()` in the `finally` whenever the socket is still open.
- **Confidence:** Suspected.

### RL-15: A Bulbul socket closed right after the handshake escapes the TTS error types
- **Where:** `app/sarvam/tts.py:635-641`, `566-578`
- **Scenario:** In `_connect`, `await ws.send(json.dumps(_config(voice)))` can raise `ConnectionClosed`. That is neither `SarvamTtsError` nor `_RetryableError`, so it escapes `_open`. In `_refill` it isn't caught (`except SarvamTtsError` only), so the refill task dies with "Task exception was never retrieved" (logged at GC through the `other` area), and the meeting is left without a warm stream until the next `_refill_soon`.
- **Fix:** Map `ConnectionClosed` from the config send to `_RetryableError`.
- **Confidence:** High (rare trigger).

### RL-16: Chime/"Listening…" can overwrite another asker's "Thinking"
- **Where:** `app/voice/answering.py:310-323`
- **Scenario:** `show_listening` checks `meeting.turn.locked()` and then awaits `pages.control(CHIME)`. While it awaits, another participant's `handle` takes the turn and sets `THINKING`, and then this task sets `LISTENING`. The tile shows "Listening…" through someone else's answer until the next state change. (A similar late overwrite: `on_report` "paused"/"stopped" from an earlier answer's segment sets `stop_reported` on the current playback, `answering.py:173-176`, because those kinds are applied before the segment lookup.)
- **Fix:** Re-check `turn.locked()` after the chime, and ignore reports for segment numbers that aren't in the current playback.
- **Confidence:** Medium.

### RL-17: Pieces of chat and transcript text can reach the log through validation errors
- **Where:** `app/ingest/meeting_ingest.py:237-240` (`log.exception` with `RecallPayloadError(f"…{error}")`), `app/recall/chat.py:41-42`, `app/sarvam/stt.py:132-137`, `app/sarvam/tts.py:291-296`
- **Scenario:** pydantic `ValidationError` strings include `input_value=…` excerpts. A chat message longer than 10,000 characters, or an unexpected Sarvam message, logs a truncated excerpt of what was said or typed, at WARNING/ERROR, with a full traceback for each Recall message.
- **Fix:** Log `error.error_count()` and the error types/locations (`[e["type"], e["loc"]]`), never `str(error)`.
- **Confidence:** High (small leak).

---

## Checked and found sound
- DB: every in-scope repository opens a short `session_factory()` block, and none holds a session across a network call. `writing_for_meeting` maps FK violations correctly. Default pool (5 + 10 overflow, `pool_pre_ping`) is enough for about 20 meetings, apart from the bursts in RL-08.
- `SarvamPool` slot accounting is safe under cancellation (`wait_for(sem.acquire())` on 3.13, release on connect failure, `_once` release on close).
- `MeetingIngest.connection` supersede logic: only the newest connection is read, and `_current` is cleaned correctly whichever connection ends first.
- `Live` hub: subscriptions are removed on exit, and the empty meeting key is deleted. A slow subscriber is closed, never blocks the publisher.
- Export rendering and material parsing run off the loop (`anyio.to_thread`). webrtcvad and Recall packet parsing are cheap. At 20 meetings × 5 participants, about 5k packet parses/s on the loop is a capacity number to watch, not a bug.
- httpx/Recall clients are created once in the lifespan and closed. `phrases.aclose()` and `TtsPool.aclose()` run on shutdown.
- Background work started through `_soon` / `_in_background` / `handle` is contained, so no escaping exception cancels the app's background task group.
