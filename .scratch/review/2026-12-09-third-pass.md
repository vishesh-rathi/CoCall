# Third pass (09-Dec-2026): single-reviewer read, no subagents

Read in full: auth (`api/deps.py`, `clerk/authenticator.py`), app composition (`main.py`), every route module, the ingest and voice websockets, `meetings/service.py`, the materials Trash and purge paths, `transcript/live.py`, `core/rate_limit.py`, `invocations/chat.py`, `voice/page.py`, and on the frontend `lib/api/http.ts`, `lib/auth.ts`, `proxy.ts`, `next.config.ts` and `useLiveTranscript`.

## Fixed (each has a test that failed first, except R2)

- **R1 (medium, regression from N2).** Asks and Verdicts hid citations using the restorable Trash list. Once N2 dropped items past 7 days from that list, a deleted Material waiting for its hourly purge was cited again, and its old answers went back into follow-up prompts.
  - Fix: `MeetingMaterials.deleted_ids()` returns every deleted Material, whatever its age, and both routes use it.
- **R2 (low).** On a subscriber falling behind, the live websocket closed the socket before stopping its other senders, so one of them could send after the close and raise.
  - Fix: senders are cancelled first, then the close runs shielded, as `_close_once_hidden` already does.
- **R3 (medium, privacy).** A Material, or its meeting, deleted while its upload was still being ingested got its documents into the Knowledge Base after the delete's withdraw.
  - The purge skipped withdrawing anything already withdrawn and erased only S3, which left searchable vectors with no row behind them.
  - Fix: the purge now always withdraws again, best effort and logged, so it is never blocked.

## Looked at and left as is

- **CSRF:** already covered in `security-llm.md` (the cookie is SameSite=Lax and the API goes through the same-origin rewrite). One correction to that note: the restore and DELETE routes take no body, so the protection rests on SameSite alone.
- **Clerk identity cache:** never prunes expired entries, but it grows by one per distinct user, which is negligible.
- **Voice page socket:** a binary frame would end it with an unhandled error. Only the holder of the meeting's secret voice token (the bot) can do that.
- **Web citation links:** restricted to http(s) at the source (`tinyfish._is_web`). Nothing renders raw HTML.

`./check.sh` is green: backend 1353 passed, frontend 249, 9/9 import contracts. Nothing is committed.
