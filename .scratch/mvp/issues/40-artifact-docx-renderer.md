# Artifact DOCX renderer

Status: resolved
Layer: L5
Blocked by: 39

## What

Turns a Version's blocks into a DOCX through the export code's Word writer and fonts (Indic scripts included).

- A title, then a line with the meeting name, date and "Prepared by CoCall for {requester}".
- The blocks: headings, paragraphs, bullet lists and tables. Each Unsupported Figure is highlighted with "⚠ not found in the call or Materials".
- "Includes Internal Materials — review before sharing" at the top when Internal Materials were ticked.
- A Sources section at the end: each Material with the pages, slides or sheets cited, and "Transcript, {start}–{time of request}".
- The AI note every export carries (ADR 0016).
- File name `{meeting}-{title}-{date}.docx`, made safe for file systems.

## Acceptance

- [x] Tests: each block type renders; flags, the Internal warning, Sources and the AI note appear; the file opens with python-docx; Hindi text renders in its script.

## Comments

**2026-12-14, from ticket 39:** a basic `artifacts/docx.py` already exists. It has the title, the "Prepared by CoCall for {requester}, {date}" line, the Internal warning, every block kind, a "⚠ Not found in the call or Materials: …" line under each block with flagged figures, and the AI note. The file is named `{title}-{date}.docx`. What this ticket still adds: the export look and fonts (Indic scripts), highlighting each figure inline, the Sources section (each Version already stores its passages), and the meeting name in the file name, which needs a lookup from `meetings` passed in by `main`.

**2026-12-14, built:**
- `artifacts/docx.py` now lays out:
  - the title, then a byline: "{meeting} · Prepared by CoCall for {requester} · {day}";
  - the Internal warning;
  - the blocks, with each Unsupported Figure highlighted yellow where it stands and followed by a small ⚠, plus a "⚠ Not found in the call or Materials: …" line under its block;
  - **Sources**: each cited Material once, with its pages, slides or sheets in the order retrieved ("pricing.pdf, page 3 and page 5"), then "The call's Transcript, {first line drawn on} to {request} (IST)" when a block cites the Transcript. The section is left out when nothing is cited;
  - the AI note last.
- The meeting's name is the client the Owner named, else "{platform} call" (`MeetingRepository.name_of`, given to `DocumentWriter` as a `core.meeting_lookups.MeetingName`). The file is `{meeting}-{title}-{day}.docx`, without the meeting when the title already names it.
- Deviation: the DOCX sets no Indic font of its own, like the Meeting Transcription's DOCX. Word picks one for Devanagari and other scripts, and the bundled Noto fonts are for PDF only. Setting the complex-script font needs python-docx's XML layer, which has no type information. Hindi text is kept as written, and a test checks it.
- Tests: `tests/artifacts/test_docx.py` covers the byline, each block kind, inline flags in paragraphs and table cells, the Internal warning, Sources, the file name, and Hindi text. The end-to-end test in `tests/api/test_artifacts.py` checks the byline and Sources in a real draft.
- Sample for review: `.scratch/mvp/samples/follow-up-enterprise-plan-for-acme-logistics-14-Dec-2026.docx`.
