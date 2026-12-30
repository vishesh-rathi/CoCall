# CoCall second review

I reviewed the current checkout, including untracked application code and the first review's changes. I compared the implementation with the MVP issues, architecture decisions and engineering standards. The strongest evidence comes from reproducing failures at transitions between stages. This report covers the additional findings.

## Product behaviour

| What could go wrong | Change and evidence |
| --- | --- |
| Delete during join could leave the bot in the call. Restoring the meeting could make a departed bot appear active. | Wait for the join handoff and record the terminal status at deletion. An in-call meeting ends. A join that never reached the call fails. See `backend/tests/meetings/test_sending_the_agent.py`. |
| A Revision could start after permanent file deletion began. The reproduction produced a foreign-key error. | Serialize the Revision check and insert with deletion. Hold the same meeting lock while restoring files and during expiration cleanup. See `backend/tests/artifacts/test_trash.py`. |
| Switching a source to Internal during moderation could still produce a public price. | Check all retrieved Materials again, even if the model omitted citations. Check queued speech before each sentence and before chat fallback. See `backend/tests/answers/test_engine.py`. |
| Someone could start speaking during synthesis. A truncated audio stream could put an entire unsaid commitment in the Transcript. | Wait for actual audio before deciding whether to speak. Drop the unfinished sentence when its full duration is unknown. Preserve completed sentences. See `backend/tests/voice/test_answering.py`. |
| Muting could leave a wake phrase active or allow a queued spoken answer to reach chat after unmute. Two voice pages could repeatedly replace each other. | Reset listeners while preserving floor tracking, invalidate queued questions, and stop a superseded page reconnecting. See `backend/tests/voice/test_voice.py`, `test_answering.py` and `test_page.py`. |
| An explicit ordinal date could support the wrong year. Decimal normalization rounded long identifiers. | Parse full dates first, including “6th of December 2026”, and compare exact decimals. See `backend/tests/artifacts/test_figures.py` and `backend/tests/export/test_numbers.py`. |
| Other Panels could show old sharing, file lists or chat mute state. A refused connection left previously loaded content visible. | Broadcast changes, refresh affected data on reconnect and unmount the meeting on access refusal. See `backend/tests/api/` and `frontend/components/panel/MeetingDetail.test.tsx`. |
| Retrying a failed Ask could overlap a follow-up. A late reply could restore a removed citation. | Disable retry while waiting and prefer a refreshed server copy with the same id. See `frontend/components/ask/AskChat.test.tsx`. |

## Engineering standards

- Centralized stale list protection for Materials, Artifacts and both Trash lists in `frontend/hooks/useMeetingList.ts`. Each list owns its own read generation. Indexing polls run one at a time.
- A failed browser preference write now takes precedence over an older readable value until storage recovers. The quota test exercises a write failure with successful reads.
- Replaced a 100 ms background indexing test loop with one awaited production poll. The old helper could leave the Verifier fixture unindexed. The voice test page now acknowledges later frames after playback resumes. The spreadsheet form test pastes sample text and still exercises keyboard saving and column ordering.

## Limits

The last sharing check and remote delivery are separate operations. A change cannot retract chat or audio already sent. Revalidation adds a database read per spoken sentence when Materials contributed. This needs latency measurement on real calls. Coordination continues to assume one backend process. External vendor behaviour, production configuration and browser audio playback require separate live validation.

## Verification

The final sequential `./check.sh` run passed. Backend results were 1,859 passed, one skipped and nine deselected. Frontend results were 310 passed across 28 files. Formatting, lint, static types and all 11 architecture contracts passed. Both staged and unstaged Git whitespace checks passed. The existing staged file was left untouched.
