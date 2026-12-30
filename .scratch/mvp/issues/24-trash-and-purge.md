# Deletion: remove now, Trash for 7 days, then purge

Status: done
Layer: L2
Blocked by: 22

## What

Replace immediate hard deletion (ticket 08) with ADR 0014, for both Meetings and Materials.

- **Delete:**
  - For a Material, its documents are deleted from the Knowledge Base at once (`DeleteKnowledgeBaseDocuments`). Its rows are marked deleted with who deleted it and when, and it disappears from every list, answer, Verdict and export.
  - Deleting a Meeting does this for all of its Materials. Its Transcript, Verdicts and Asks are hidden too, and the bot is asked to leave, as today.
  - The S3 files stay.
- **Trash:**
  - The Panel has a Trash view. A Meeting appears in its Owner's Trash; a Material appears in its Meeting's Trash.
  - Each entry shows how many days are left.
  - **Restore** un-marks the rows and re-ingests the Material from S3. It shows as Indexing again until ready.
  - Only the Owner can restore a Meeting. The Owner or a Delegate can restore a Material.
- **Purge:**
  - A scheduled job in the app's lifespan permanently deletes S3 files and rows that have been deleted for more than 7 days.
  - It leaves one audit record per purge: who deleted what, when deleted, when purged. The record holds no content.
- **Delete permanently:** skips the Trash and purges at once, behind a stronger confirmation step.
- **Read paths:** every repository read excludes deleted rows. The ingest websocket refuses a Meeting in the Trash.

## Acceptance

- [x] Right after a delete, no answer, Verdict, Ask or export can draw on the deleted Material or Meeting. A test checks this through the search function and the repositories.
- [x] Restoring within 7 days brings back the Material, re-ingested, and the Meeting with its Transcript.
- [x] After 7 days the job leaves no rows or S3 objects behind, checked directly, only the audit record.
- [x] "Delete permanently" purges at once.
- [x] Only the Owner deletes or restores a Meeting. The Owner or a Delegate deletes or restores a Material.
- [x] The privacy notice text states the 7-day purge, and that copies already sent to Sarvam, OpenRouter, Recall and TinyFish are outside it.

## Comments

**2026-12-01: implemented**

Implemented `deleted_at`/`deleted_by` on meetings and Materials, a `purges` audit table, and the hourly purge job in the lifespan.
- **Routes:** `DELETE` takes `?permanently=true`. The Owner's Trash is `/api/meetings/trash` and `/api/meetings/trash/{id}/restore`; a meeting's Material Trash is `/meetings/{id}/materials/trash` and `.../{mid}/restore`.
- **Privacy notice:** the text is in the delete confirmations (`frontend/lib/trash.ts`).
