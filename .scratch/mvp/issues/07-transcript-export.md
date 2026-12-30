# Transcript export (Markdown and DOCX)

Status: resolved
Layer: L1
Blocked by: 06

## What

An Owner or Delegate clicks **Export** in the Panel. The backend sends the stored Transcript to a model, which produces a readable copy:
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

**2026-11-20, resolved:** merged into integration branch `mvp-l1` from `ticket-07-clean-export`; review fixes applied in `review-fixes`. Unverified until a live call: real-model cleaning and translation quality, whether the `claude-sonnet-5-5` model id is valid, and the spot-check of 10 numbers on a real call (live test needs `ANTHROPIC_API_KEY`). The facts guard compares numbers with their scale words; numbers spoken as words remain uncaught.

**2026-11-20, superseded in part by ticket 11:** the export is now the "Meeting Transcription" document (title, meeting details, one timestamped line per Utterance), adds PDF and a native or code-mixed script choice, and the figures guard compares numbers in any script's digits instead of a list of scale words. "Clean Export" is no longer a term.
