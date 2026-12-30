# Artifact records and the background job

Status: resolved
Layer: L5
Blocked by: none

## What

The storage and job machinery every Artifact type shares (ADR 0019). No generation yet: a fake writer stands in.

- Migration: `artifacts` (meeting, requester, type, request text, length, sources ticked, title, created) and `artifact_versions` (artifact, number, status Queued / Writing / Ready / Failed, failure reason, blocks JSON, retrieved passages, Unsupported Figure count, S3 key, created).
- `POST /api/meetings/{id}/artifacts` (Owner or Delegate, `can_view`): validates type, request text (1–500 characters), length, and at least one source. Refused with 409 while another Artifact or Revision is in progress in the meeting, and with 429 past 5 an hour per person across meetings (`RateLimiter`, Revisions share it).
- `GET /api/meetings/{id}/artifacts`: every Artifact of the meeting with its Versions and requester, shared with the Owner and all Delegates.
- `GET /api/meetings/{id}/artifacts/{aid}/versions/{n}/file`: streams the file from S3 (`ap-south-1`).
- The job is an asyncio task in the backend process with a 3-minute time limit and no retry. Status changes are pushed over the meeting websocket as `{"type": "artifact", …}`.
- On startup, Versions still Queued or Writing become Failed with "Interrupted, please try again".

## Acceptance

- [x] API tests: Owner and Delegate can create and list, strangers can't; the second request in a meeting gets 409; the sixth in an hour gets 429; a timed-out job is Failed; a restart fails anything that was running.
- [x] The websocket sends each status change to a subscribed Panel.

## Comments

**2026-12-14, built:**
- `app/artifacts/` (model, repository, service), migration `0020_artifacts`, `app/api/routes/artifacts.py`, `aws.S3ArtifactFiles` (shared boto3 client setup moved to `aws/clients.py`), `ARTIFACTS_PER_HOUR` (default 5), and `artifact` messages on the live websocket.
- Until ticket 39, the production writer is `NotYetWriting`: every request ends Failed with "CoCall couldn't write this one. Please try again."
- Tests: `tests/api/test_artifacts.py` covers create and download, sharing with Delegates, a stranger getting 404, 409 for a second request, 429 per person across meetings, only documents for now, invalid bodies, a failing writer, a failing store, the time limit, a restart, and live pushes. `tests/api/test_access.py` now walks the new routes too.
- Deviations:
  - The `blocks` and `passages` columns arrive with ticket 39, which defines their shape.
  - The file route redirects to a 5-minute S3 link, as Materials do, rather than streaming the file through the backend.
  - An S3 file left behind by a purged meeting is ticket 44's job.
