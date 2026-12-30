# Artifacts in the Trash and purge

Status: resolved
Layer: L5
Blocked by: 38

## What

Following ADR 0014:
- An Artifact can be moved to the Trash (all its Versions), restored within 7 days, or deleted permanently. Purging removes its S3 files and rows.
- A meeting's Artifacts go to the Trash and are purged with it.
- Purging a Material leaves existing Versions unchanged. The Panel marks them "drew on a removed Material" (ADR 0019).

## Acceptance

- [x] Tests: trash, restore, purge, purge with the meeting, the removed-Material mark; nothing in the Trash is listed or downloadable.

## Comments

**2026-12-14, built:**
- `DELETE /api/meetings/{id}/artifacts/{aid}` moves every Version to the Trash, and `?permanently=true` purges it at once (from the Trash too). `GET …/artifacts/trash` lists what can still be restored, with `purge_at`. `POST …/artifacts/{aid}/restore` restores one within 7 days. An Artifact being written can't be deleted (409). One in the Trash is neither listed, downloadable nor revisable (404).
- Purging erases the Versions' S3 files first (`ArtifactFiles.erase`, one `delete_objects` call), then the rows, then writes a content-free `purges` record of kind `artifact` (migration 0022 widens the check constraint). If the files can't be erased, nothing else happens and it's retried next round. `Artifacts.purge_expired` runs in the hourly Trash purge.
- A meeting's Artifacts go with it: `meetings.EveryContents(materials, artifacts)` is the meeting's `MeetingContents`, and `Artifacts.erase_meeting` erases every Artifact's files, those in the Trash included, before the meeting's rows cascade.
- "Drew on a removed Material": each Version knows the Materials its blocks cite (from the stored blocks and passages). The service marks a Version whose cited Material is no longer present (in the Trash or purged), on listing and on each live push. The Version itself is unchanged.
- Tests: in `tests/api/test_artifact_revisions_and_trash.py`, trash and restore (not listed or downloadable meanwhile, files kept), permanent purge, the in-progress refusal, a file store that fails, the removed-Material mark through a real draft, and a meeting purged with its Artifacts' files. `tests/artifacts/test_trash.py` covers expiry after 7 days with an audit record, no restore past retention, and a failed erase left for the next round.
