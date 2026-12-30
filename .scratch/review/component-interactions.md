# Component interaction review

This pass followed work across the HTTP routes, websocket, background tasks, Postgres, file storage, model calls and React state. The review used the current working tree, including the first two rounds of changes. Tests deliberately delayed operations, changed their ordering or injected failures. The results describe the exercised paths.

## Product behaviour

| Interaction | Reproduction and fix | Evidence |
| --- | --- | --- |
| Sharing and indexing | Poll during a sharing change, before the new ingestion is submitted. The old index can still say Ready. Polls now skip meetings with file work in progress, reread the pending item under the file lock and reset the deadline for each new ingestion. | `backend/tests/materials/test_service.py` |
| Indexing and answers | Repeated status errors bypassed the timeout. A failed, unscreened file could also leave answers waiting forever. Status errors count toward the deadline and only a Ready file can wait solely for screening. | `backend/tests/materials/test_service.py` |
| Retrieval and verification | Let the index finish after retrieval but before storing a Verdict. The Ready callback finds nothing. A pre-retrieval check now preserves eligibility for the scheduled retry. | `backend/tests/verifier/test_verifier.py` |
| Two private Ask conversations in separate tabs for one person | Pause an answer, ask a follow-up or clear from another tab, then release it. Follow-ups now run in order. Clear invalidates earlier work and a late attempt to save returns HTTP 409. Clearing does not wait for the model. | `backend/tests/answers/test_concurrent_asks.py` |
| Artifact storage and status | Lose the database acknowledgement immediately before or after Ready commits. A pending Version becomes Failed if the database accepts the recovery write. An already committed Ready survives. Both cases publish the stored status. The deadline covers generation, storage and finalization. | `backend/tests/artifacts/test_trash.py` |
| Call termination and mutes | Polling and deletion can both report the end. Wind-down callbacks now run once for a remembered meeting. The database rejects mute changes to closed calls. Live mute updates are serialized with persistent updates. | `backend/tests/core/test_lifetimes.py`, `backend/tests/meetings/test_sending_the_agent.py` |
| Voice page replacement | Queue an old playback report while replacing a socket. Only the current page can supply reports. Terminal socket closes also stop buffered playback. A refused voice connection now receives its close code after the handshake. | `backend/tests/voice/test_page.py`, `backend/tests/api/test_voice.py` |
| Panel synchronization | A late file edit could override a newer sharing state. An unchanged list of speaker keys could leave an obsolete local override. A reconnect could show cleared questions and miss new ones. A failed meeting poll now removes the view on HTTP 403 or 404 even if the live socket is offline. | `frontend/components/materials/MeetingMaterials.test.tsx`, `frontend/components/panel/TalkTimeCard.test.tsx`, `frontend/components/ask/AskChat.test.tsx`, `frontend/components/panel/MeetingDetail.test.tsx` |

## Engineering standards and tradeoffs

- The shared list hook reconciles edits that overlap a newer revision by reading current state. This can cost an extra request when a Panel receives its own notification before the HTTP reply.
- Private conversations use per-person, per-meeting coordination. The in-memory state expires when callers release it. Different people can still ask concurrently. The single-worker assumption remains.
- Artifact status updates are conditional on the stored Version still being in progress. If the database remains unavailable through recovery, startup cleanup is still needed. A synchronous cloud operation already running in a worker thread may finish after the nominal timeout.
- The verifier can retry on its next scheduled sweep. The result need not change immediately on indexing completion.
- Tests use local Postgres, simulated providers, Node and a simulated browser environment. No real customer calls, production services or paid model evaluations were used.

## Verification

- The final backend check passed formatting, lint, type checks, all 11 import contracts and 1,871 tests. One test was skipped and nine were deselected. An earlier run measured 20.4 ms against the 20 ms transcript reuse budget. It passed in isolation and in the full rerun with the original threshold.
- The final frontend check passed formatting, lint, type checks and all 314 tests across 28 files. A stronger overlapping Ask test caught a missing turn from a second tab during an outstanding POST. The Panel now reloads after an overlapping read and write, retaining the current citation snapshot and avoiding duplicate answers.
