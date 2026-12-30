# Artifact Revisions as new Versions

Status: resolved
Layer: L5
Blocked by: 39, 40, 41

## What

- `POST /api/meetings/{id}/artifacts/{aid}/revisions` with a change request (1–500 characters): Owner or Delegate, under the same one-in-progress and per-person limits as creation. At most 10 Versions per Artifact.
- The model gets the latest Version's blocks, the change request, the Transcript and the retrieval kept from v1 (retrieved afresh if a cited Material was purged). It returns a **complete** new set of blocks, which are figure-checked and rendered as the next Version.
- Versions are immutable. The Panel shows a Revise box on each Artifact and lists every Version.

## Acceptance

- [x] Tests: a Revision makes v2 without touching v1; the eleventh Version is refused; Revisions count toward the rate limit; a failed Revision leaves earlier Versions downloadable.

## Comments

**2026-12-14, built:**
- `POST /api/meetings/{id}/artifacts/{aid}/revisions` with `{"change": "…"}` (1–500 characters). It runs under the same one-in-progress-per-meeting and per-person hourly limits as creation (`Artifacts._claim`). It refuses an eleventh Version (409, `MAX_VERSIONS` = 10) and an Artifact with no Ready Version to start from (409). Each Version records its `change`.
- A Revision starts from the **latest Ready** Version, so a failed Revision is skipped. `Drafter.revise` sends the original request, that Version's blocks as JSON in `<current_version>`, the change in `<change>`, the Transcript up to the Revision, and that Version's passages. The passages are kept only if every one of their Materials is still present **and** still of a sharing ticked. Otherwise they're retrieved afresh for request + change, and the old passage ids are stripped from the blocks shown. A Material made Internal since can't leak into a Revision without Internal ticked. The model returns a complete new set of blocks, which are figure-checked (the change's own figures count as a source) and rendered as the next Version. Its byline and Transcript range use the Revision's time, and its file name ends `-v2` and so on.
- `change` and `current_version` were added to the prompt tags `untrusted` escapes.
- `ArtifactView` gains `revisable` and each Version's `change`. The Revise box is part of ticket 41's card.
- Fixed in passing: a block could cite the Transcript when it wasn't ticked. `_sources` now drops "T" then.
- Tests: `tests/api/test_artifact_revisions_and_trash.py` covers v2 leaving v1 and its file untouched, the eleventh refused, Revisions counting toward the hourly limit, waiting for one in progress, a failed Revision leaving v1 downloadable (and the next Revision starting from v1), a failed v1 that can't be revised, length validation, and Delegate yes / stranger no. `tests/artifacts/test_revising.py` covers the whole version and change in the prompt, the Transcript up to the Revision, fresh retrieval after a cited Material was deleted or made Internal, and prompt-tag escaping.
