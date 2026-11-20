# Clean Export (Markdown and DOCX)

Status: ready-for-agent
Layer: L1
Blocked by: 06

## What

An Owner or Delegate clicks **Export** in the Panel. The backend sends the stored Transcript to a model, which produces a **Clean Export**:
- remove fillers and false starts,
- merge consecutive Utterances by the same speaker into turns,
- keep the original language (Hinglish stays Hinglish),
- optionally add an English translation.

Output as Markdown and DOCX. The stored Transcript is never modified (ADR 0004).

## Acceptance

- [ ] Both formats download, with speaker headings and timestamps for each turn.
- [ ] Facts and figures are unchanged. Spot-check 10 numbers against the stored Transcript.
- [ ] The "Include English translation" option works on a Hinglish call.
- [ ] Only the Owner and Delegates can export.

## Comments
