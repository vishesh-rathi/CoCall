# Meeting Materials: upload, convert, mark Internal or Shareable

Status: resolved
Layer: L2

## What

The Owner or a Delegate uploads Meeting Materials for a meeting from the Panel: PDF, DOCX, PPTX, XLSX, CSV or TXT. Each is converted to text on upload (PDF pages and slides keep `[Page N]` / `[Slide N]` markers so answers and Corrections can cite them) and stored with the meeting. Every upload is Internal; the Owner or a Delegate can mark it Shareable, back to Internal, or delete it. Deleting the meeting deletes its Materials.

Materials go into the model's context in full (ADR 0006). A meeting's Materials have one budget, `MAX_MEETING_MATERIALS_CHARS`; an upload that would exceed it is refused with a message saying so, rather than silently truncated. Accuracy at large sizes (a 500-page PDF) is measured in ticket 16, which decides whether retrieval is needed.

## Acceptance

- [ ] Each format converts to readable text; a file that can't be read is refused with a clear message, nothing stored.
- [ ] Uploads start Internal; sharing can be switched both ways; delete removes it.
- [ ] Only the Owner and Delegates can list, upload, change or delete Materials.
- [ ] An upload past the meeting's budget is refused (413) and names the limit.

## Comments

**2026-11-21, resolved:** built on `mvp-l1` (uncommitted), with tests against real Postgres and faked model, Recall and Sarvam. Not yet tried on a real call: that is ticket 16.

**2026-12-01:** Conversion to stored text, context placement and the per-meeting budget are superseded by ADR 0010 and ticket 22.
