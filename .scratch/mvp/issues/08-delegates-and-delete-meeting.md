# Delegates and meeting deletion

Status: resolved
Layer: L1
Blocked by: 05

## What

The Owner can add Delegates to a meeting by email. They sign in and get the same access. The Owner can delete a meeting, which permanently removes its Transcript, Utterances and any stored audio, after a confirmation step.

## Acceptance

- [ ] A Delegate sees the live Transcript and can export it. A non-Delegate can't.
- [ ] Deleting a meeting removes all its rows and files, which you check directly in the database.
- [ ] Only the Owner can add or remove Delegates or delete the meeting.

## Comments

**2026-11-20, resolved:** merged into integration branch `mvp-l1` from `ticket-08-delegates-delete`; review fixes applied in `review-fixes`. A real-Postgres test confirms deletion leaves no rows. CoCall stores no audio, and Recall runs with `retention: null`.

**2026-12-01:** immediate permanent deletion is superseded by ADR 0014 and ticket 24 (Trash for 7 days, then purge).
