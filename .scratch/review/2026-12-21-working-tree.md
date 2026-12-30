# CoCall working tree review · 21 December 2026

## Product and scope

CoCall joins sales and client calls on Google Meet, Zoom and Teams. The Owner sends the Agent and can give Delegates access to the Companion Panel. A speaker marked as being on the Owner's Side can support a commercial commitment without gaining Panel access.

The backend composes the following flows in `backend/app/main.py`.

1. Clerk supplies identity. Meeting access is checked for HTTP and live connections. Recall supplies participant audio or fallback transcripts, meeting chat and the Output Media page for voice.
2. Speech detection and Sarvam produce speaker-attributed Utterances. The Recorder stores them before publishing and triggering verification. The Transcript is the common record. Export cleaning operates on a copy.
3. Chat and voice Invocations use meeting-visible evidence. The private Panel supports Asks, including Internal Materials. The Verifier checks Claims against Materials and eligible public sources. Corrections stay private.
4. Meeting Materials pass through isolated parsing, storage, indexing and screening. Postgres determines what can be used. S3 holds files and Bedrock retrieves passages.
5. The Panel requests documents, spreadsheets and decks. A Revision creates a new immutable Version. Removing a Material affects subsequent retrieval and Revisions. ADR 0019 preserves existing Versions.
6. The Next.js Panel fetches stored data and subscribes to live updates. The single backend worker owns live subscriptions, rate windows, in-flight jobs and per-meeting coordination.

The review used the working tree, including untracked application code, against the MVP spec, issue files, glossary, ADRs and engineering standards. The old tracked `panel/` and `backend/src/` no longer represent this checkout. Review depth varied by area. Regression tests concentrated on the places where data crosses a process, storage or audience boundary.

## Standards

| Confirmed problem | Change and evidence |
| --- | --- |
| Cancelling an export waiter detached the lock while a paid model pass was running. | Active callers retain a shared lock. Joins and Verifier passes use the same implementation. See `backend/tests/export/test_exports.py`. |
| A full live queue could accept later messages before reporting the gap. | Freeze the queue at the first miss, drain its intact prefix and signal reconnect. See `backend/tests/transcript/test_live.py`. |
| Rate limiting rebuilt every active window on each acquisition. A zero count could leave an empty deque. | Reject nonpositive counts and expire only the oldest idle keys. See `backend/tests/core/test_rate_limit.py`. |
| Upload serialization ran on the event loop. | Start the reader off-loop and shield process cleanup. A test checks which thread serializes the argument in `backend/tests/materials/test_sandbox.py`. |
| A failed audit insert left no row to retry. | Use one Postgres transaction for deletion and its content-free audit row. The rollback test forces an insert failure and retries in `backend/tests/materials/test_service.py`. |
| An uncited Artifact could be stranded by an unrelated Material lookup. | Skip that lookup, ensure committed work is scheduled and isolate notification failure. See `backend/tests/artifacts/test_trash.py`. |
| One noisy wall-clock observation failed the baseline privacy test. | Keep its 20 ms threshold and assess the median of five distinct appended lines. Check the exact new phone span on every sample. |

## Spec

| Confirmed problem | Change and evidence |
| --- | --- |
| Partial S3 deletion looked successful. A writer could also upload after its meeting was purged. | Check per-key failures, coordinate uploads and purge, and check existence before storing a finished Version. See `backend/tests/aws/test_knowledge_base.py` and `backend/tests/artifacts/test_trash.py`. |
| Late speech could be stored, pushed and checked after a meeting moved to Trash. | Lock a present meeting through each dependent insert. Both soft and permanent deletion are exercised in `backend/tests/ingest/test_meeting_ingest.py`. |
| Deletion during retrieval or generation could put a passage back into an Ask or Verdict. | Recheck returned Materials and coordinate citation writes with cleanup. Keep the person's answer under ADR 0018, exclude it from model history and recompute affected Verdicts. See `backend/tests/answers/test_late_citations.py`. |
| Removing passage IDs still sent the old Version's text after a sharing change. | Omit the whole old Version when its evidence is disallowed. Rebuild from eligible sources or refuse if empty. See `backend/tests/artifacts/test_revising.py`. |
| A scaled amount supported its raw digits. Some dates escaped checks. A version string could crash numeric conversion. | Check whole dates, full amounts and chart header units. See `backend/tests/artifacts/test_figures.py` and `test_deck_drafting.py`. |
| Removed Corrections and alerts survived changes. People with identical names shared a Transcript turn. | Refresh on removal, restoration and reconnect, retain in-flight pushes, dismiss obsolete alerts and compare participant keys. See `frontend/components/verdicts/Verdicts.test.tsx`, `frontend/components/ask/AskChat.test.tsx` and `frontend/lib/transcript.test.ts`. |

## Limits

- The checks use temporary Postgres and simulated vendor responses. Real calls, paid model evaluations, production cloud permissions and Linux memory limits require separate verification.
- File deletion and Postgres commits cannot be atomic across S3, Bedrock and Postgres. A failure can leave only some files deleted. Retaining the database rows permits a retry. It cannot recover a file already removed.
- The per-meeting locks assume the documented single worker. Uploads and file deletion for the same meeting may wait on one another. Multi-worker deployment would require shared coordination.
- This review does not certify the absence of other defects. In particular, model accuracy, recognition of every language or numerical form and real call latency cannot be established by these tests.

## Verification

The final `./check.sh` passed. Backend tests recorded 1,848 passes, one skip and nine deselections. All 306 frontend tests passed across 26 files. Formatting, lint, type checks and all 11 architecture contracts passed. `git diff --check` also passed.
