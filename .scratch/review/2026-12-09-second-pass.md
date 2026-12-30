# Second review pass, 09-Dec-2026

This pass ran after the first pass's fixes (`2026-12-09-findings.md`) and the meeting-lifetime module. It covered all three layers. Five Sonnet reviewers looked at:
- backend security;
- backend runtime;
- the frontend;
- the data layer;
- cross-layer contracts.

I re-checked every item below against the code, and where marked, against the running dev backend or the dev database. All are now fixed; see the status at the end.

## Fix first

| # | Sev | Where | Finding | Verified by |
|---|---|---|---|---|
| N1 | Med | `api/routes/transcript.py:101`, `frontend/hooks/useLiveTranscript.ts:17,77` | A refused live websocket (signed out, no access, wrong Origin) is closed before `accept()`. Uvicorn answers that with **HTTP 403**, so the browser sees close code 1006, not 1008. `refused` never shows, and the page reconnects every second forever, renewing the session each time. Only the post-accept access recheck sends a real 1008. Backend tests miss it because TestClient reports 1008 either way. Reconnects also have no backoff or jitter. | A websocket client against the dev backend got `InvalidStatus 403`. |
| N2 | Med | `meetings/service.py:349-351`, `materials/service.py:297-299`, `main.py:372-380` | The Trash purge has no per-item try. One meeting whose S3 or Knowledge Base erase fails stops every later purge, Materials included, every hour. **And** a meeting restored while a purge round is under way is still deleted: the list is read once, and `repository.delete` doesn't check `deleted_at`. | Code read. |
| N3 | Med | `meetings/service.py:201-210` | The per-Owner join lock is dropped while a waiter holds it. anyio's `Lock.release()` hands the lock straight to the next waiter, so `tasks_waiting` is already 0 and the entry is popped. A third join creates a fresh lock and runs alongside the second. Both pass `active_count`, so the Owner can exceed `JoinLimits.active` and more bots are billed. | anyio `_asyncio.py:2083-2088`. |
| N4 | Med | `migrations/env.py:17`, `0010:33/79`, `0011:48-49/68` | Migrations don't get the naming convention, so 0010 and 0011 create constraints named `state_known` and `outcome_known`. Their downgrades drop `ck_materials_state_known` and `ck_verdicts_outcome_known`, which don't exist, so **downgrading past 0011 fails**. Tests only run `upgrade head`. | Dev DB `pg_constraint` shows `state_known` and `outcome_known`. |
| N5 | Med | `api/routes/materials.py`, FastAPI `routing.py:468` vs `:528` | FastAPI reads a form body before it resolves dependencies. An **unauthenticated** POST of up to 51 MB to `/api/meetings/<any>/materials` is fully received and spooled before the 401. Parallel requests cost disk, memory and bandwidth on the single worker. | FastAPI source. |

## Worth fixing

| # | Sev | Where | Finding |
|---|---|---|---|
| N6 | Low-Med | `migrations/0001`, `0007` | `verdicts.utterance_id` and `utterances.participant_id` are cascade FKs with no index (confirmed in the dev DB). A meeting purge scans `verdicts` once per utterance removed. |
| N7 | Low-Med | `tinyfish/client.py:82,118-122` | There is one process-wide TinyFish budget (1000 fetches a day) and no per-meeting or per-Owner share. A busy or hostile meeting, through `@CoCall` web questions or many web-eligible claims, can spend it, and web checks and answers stop for everyone until the next UTC day. |
| N8 | Low-Med | `export/markdown.py:13-19` | Participant names and spoken text go into the `.md` export unescaped. A participant named like a link or HTML becomes headings, links or raw HTML in whatever viewer opens it. |
| N9 | Low | `verifier/service.py:175-178,201-204`, `verifier/repository.py:87-96` | The web-retry sweep reads Verdicts outside `_pass` and writes back with an unconditional `UPDATE`. This can overwrite a newer outcome. `forget_material` takes no `_pass`, so a rejudge in flight can rewrite a quote that a purge just removed (ADR 0014). The window is narrow. |
| N10 | Low | `voice/giving_way.py:65-72` | `flush()` cancels the control sender unconditionally. A STOP already taken off the queue and mid-`send_text` is lost, so after a mute the Agent can keep talking until its audio drains. |
| N11 | Low | `voice/answering.py` `run()` finally, `voice/page.py:155`, `sarvam/tts.py:482` | An answer ending after `lifetimes.over()` writes `pages.set_state` back into a dict that was already cleared, so it leaks one entry per meeting. `TtsPool.stream()` after `release()` reopens two warm Bulbul sockets that are never released. |
| N12 | Low | `frontend/hooks/useApiErrors.ts:13` | When a session dies mid-page, the user goes to `/sign-in` with no `redirect_url`, so after signing in they land on `/`, not their meeting. The middleware path keeps it. |
| N13 | Low | `core/db.py:54-57` | `writing_for_meeting` maps *any* foreign-key violation to `MeetingGoneError`. `add_delegate` doesn't use it, so a delete race surfaces as a raw `IntegrityError` (500). |
| N14 | Low | `materials/service.py:107-120` | An upload racing a meeting purge leaves its S3 original and Knowledge Base documents orphaned. Nothing lists S3 by prefix to catch them. |

## Docs and consistency

| # | Where | Finding |
|---|---|---|
| D1 | `.scratch/mvp/spec.md:5`, ADRs 0003 and 0006 | `PRD.md` is cited, but it was deleted. |
| D2 | `.scratch/mvp/spec.md:47` | The accepted formats leave out Markdown (`.md`), which both sides accept. |
| D3 | `.env.example:2`, `architecture.md` | The file is described as "CoCall's only settings (config.py)", but it also holds `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` and `UVICORN_WS_MAX_SIZE`. `serve.sh` ignores the latter. `COCALL_BACKEND_URL` (`next.config.ts:4`) isn't listed. |
| D4 | `routes/auth.py:17` | `GET /api/me` has no frontend caller. Only backend tests and stale stubs in `Meetings.test.tsx` use it. |
| D5 | `useLiveTranscript.ts:49-50`, `architecture.md:178` | Both claim refusals arrive as 1008 (see N1). |
| D6 | `CorrectionsCard.tsx:243-246`, `CorrectionToast.tsx:27`, `ExportMenu.tsx:76,96` | User-facing "alert" contradicts GLOSSARY's _Avoid_ entry for Correction. "Transcription" is used where GLOSSARY says "Meeting Transcription" or "Transcript". |
| D7 | `api/errors.py:25-32` | Error `detail` values are English sentences shown verbatim, not codes. `_INVALID_FIELD` picks a message by field name anywhere in the error location, so a new field named `email`, `url` or `file` silently inherits a wrong message. |

## Checked and clean

- **Authorization.** Every route is scoped through `VisibleMeeting`, with no IDOR. Owner-only actions are gated.
- **Tokens.** Hashed ingest and voice tokens are refused once a meeting is over.
- **Uploads.** Upload safety and the sandbox hold.
- **SSRF.** There is no server-side fetch.
- **XSS and stored data.** There is no `dangerouslySetInnerHTML`. Web URLs are filtered to http(s) in the backend (`tinyfish._is_web`), and React 19 blocks `javascript:` hrefs. `useStored` parses defensively.
- **Delete cascades.** Every table that references a meeting cascades.
- **Status changes.** Status transitions are atomic.
- **API contract.** Paths, fields and enums match field for field.
- **Settings.** `.env.example` and `config.py` agree.

## Rejected or unconfirmed

- **Citation `href` XSS.** The backend filter and React 19 already cover it.
- **Prompt injection pushing plain internal words into a web query.** No mechanism was shown. The audience boundary is enforced in code.
- **No global account cap.** This depends on the Clerk sign-up policy.
- **Pending Ask reappearing after a clear.** Not reproduced.
- **Recall naive timestamps.** Not shown that Recall sends them.
- **Missing indexes for `indexing()`, `active()` and JSONB containment, and N+1 per-flag lookups.** Real, but harmless at this scale.
- **The `the_only_backend` lock lost on a Neon disconnect.** Already documented as a startup-only check.
- **Concurrent migrations from two instances.** Same as above.

## Status after the fix pass (09-Dec-2026)

Everything above is fixed. Each behaviour change has a test that failed first. `./check.sh` is green: backend 1351 passed, frontend 249, 9/9 import contracts, no lint warnings. Nothing is committed.

- **N1.** The live websocket accepts the handshake, then closes with 1008, so a browser sees the refusal. Reconnects back off from 1 s, doubling to 30 s with jitter, and reset after `subscribed`.
- **N2.** Each Trash item is purged in its own try. Items past their 7 days are neither listed nor restorable, checked in the restore's own `UPDATE`.
- **N3.** The join lock is counted by holders and waiters, like the Verifier's `_pass`.
- **N4.** The 0010 and 0011 downgrades drop the constraints by their real names. `tests/test_migrations.py` runs `upgrade head → downgrade base → upgrade head` on a fresh database.
- **N5.** `UploadSizeLimit` answers 401 before reading any of the body, and reads at most 4 upload bodies at once.
- **N6.** Migration 0019 indexes `verdicts.utterance_id` and `utterances.participant_id`.
- **N7.** `WEB_LOOKUPS_PER_MEETING_PER_DAY` (default 100) is one shared per-meeting `RateLimiter`, used by Answers and the Verifier.
- **N8.** The Markdown export escapes markup characters in names and text, and keeps each on one line.
- **N9.** `VerdictRepository.replace(..., was=)` writes only if the row is unchanged since it was read.
- **N10.** `GivingWay.flush` lets the sender finish, bounded at 2 s, instead of cancelling it.
- **N11.** `MeetingLifetimes.keep` ignores writes for a meeting that is over. `TtsPool` keeps nothing warm for a released meeting.
- **N12.** Signing out mid-page returns to that page after sign-in.
- **N13.** Only `fk_*_meeting_id_meetings` violations read as `MeetingGoneError`. `add_delegate` uses `writing_for_meeting`.
- **N14.** An upload whose meeting was purged meanwhile erases its own files and answers as gone.
- **D1–D7.** Done as follows:
  - The spec no longer cites `PRD.md` and lists `.md` uploads. The ADRs keep their historical mention.
  - `.env.example` says which entries are frontend-only or `dev.sh`-only, and adds `COCALL_BACKEND_URL`.
  - The stale `/api/me` stubs are gone; the endpoint stays and is documented as not called by the frontend.
  - Docs describe the 1008 refusal.
  - "Correction alert" is now "Correction", desktop "alerts" are now "notifications", and exports say "Meeting Transcription".
  - Field-specific error messages match the exact field location.
