# `@CoCall` chat Invocation

Status: resolved
Layer: L2
Blocked by: 14

## What

The Agent subscribes to meeting chat (Recall's `participant_events.chat_message` on the same ingest websocket). A message that starts with `@CoCall` (any case) is an Invocation from any participant: the Agent answers it in meeting chat through the Q&A engine's in-meeting audience. Answers fit Google Meet's 500-character chat limit. Other chat, including the Agent's own messages, is ignored. If the model fails, the Agent says it couldn't answer rather than staying silent. Answering never holds up the audio stream.

## Acceptance

- [ ] `@CoCall what did Priya say about pricing?` gets an answer in chat within about 5 s.
- [ ] Messages not addressed to the Agent get no reply.
- [ ] Every chat answer is at most 500 characters.

## Comments

**2026-11-21, resolved:** built on `mvp-l1` (uncommitted), with tests against real Postgres and faked model, Recall and Sarvam. Not yet tried on a real call: that is ticket 16.

**2026-12-23, amended (usage-path review):** simultaneous questions past `max_concurrent` wait their turn instead of being ignored, overlapping answers name their asker, a meeting over its limits is told so once a minute, and a greeting may come before `@CoCall`.
