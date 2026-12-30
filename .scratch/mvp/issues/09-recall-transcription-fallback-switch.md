# Debugging fallback: switch to Recall's built-in transcription

Status: resolved
Layer: L1
Blocked by: 04

## What

A config switch makes a meeting use Recall's built-in real-time transcription (for example `soniox_streaming` or `deepgram_streaming`, with separate streams per participant) instead of our Sarvam pipeline. Both write the same Utterance records. This is for debugging only, for example to tell a Sarvam problem apart from a pipeline problem.

## Acceptance

- [ ] With the switch on, a call produces Utterances in the same tables and the Panel looks the same.
- [ ] The default stays Sarvam.

## Comments

**2026-11-20, resolved:** merged into integration branch `mvp-l1` from `ticket-09-recall-fallback`; review fixes applied in `review-fixes`. Turn it on with `TRANSCRIPTION_SOURCE=recall`. The chosen provider's API key must also be added in the Recall dashboard. Unverified until a live call.

**2026-12-04:** with `TRANSCRIPTION_SOURCE=recall`, every meeting is joined with voice off, whatever the Owner asks: no voice page, no voice token, and a Disclosure Notice without the ask-aloud line. The Wake Phrase is only heard in Sarvam's text, so voice (ADR 0015) needs the Sarvam path.
