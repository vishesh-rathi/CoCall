# Store meetings and the Transcript in Postgres

Status: resolved
Layer: L1
Blocked by: 03

## What

A schema for Meeting (platform, URL, Owner, Recall bot ID, status, start and end), Participant (as reported by Recall) and Utterance (Meeting, Participant, start and end, text, language). The speech pipeline writes Utterances as they are finalized. The Transcript is stored **as spoken** (ADR 0004), with no cleanup.

## Acceptance

- [ ] After a call, `Meeting → Utterances ordered by start` reproduces the conversation.
- [ ] Utterances arriving out of order from different speakers are ordered correctly by timestamp.
- [ ] Migrations are tracked (for example with Alembic).

## Comments

**2026-11-20, resolved:** merged into integration branch `mvp-l1` from `ticket-04-transcript-store`; review fixes applied in `review-fixes`. Run migrations with `uv run alembic upgrade head` from `backend/`. All acceptance criteria are covered by tests against real Postgres.
