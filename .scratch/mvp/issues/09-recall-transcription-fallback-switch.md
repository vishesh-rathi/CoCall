# Debugging fallback: switch to Recall's built-in transcription

Status: ready-for-agent
Layer: L1
Blocked by: 04

## What

A config switch makes a meeting use Recall's built-in real-time transcription (for example `soniox_streaming` or `deepgram_streaming`, with separate streams per participant) instead of our Sarvam pipeline. Both write the same Utterance records. This is for debugging only, for example to tell a Sarvam problem apart from a pipeline problem.

## Acceptance

- [ ] With the switch on, a call produces Utterances in the same tables and the Panel looks the same.
- [ ] The default stays Sarvam.

## Comments
