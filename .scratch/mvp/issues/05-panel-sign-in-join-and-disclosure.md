# Companion Panel: Owner sign-in, join by link, Disclosure Notice

Status: resolved
Layer: L1
Blocked by: 04

## What

A Next.js Companion Panel with sign-in (Google sign-in is the simplest). A signed-in user pastes a Meet, Zoom or Teams link and clicks **Join**, which creates a Meeting with them as **Owner** and sends the Agent. When the Agent joins, it posts the **Disclosure Notice** in meeting chat ("CoCall is transcribing this meeting for {Owner name}"), and its camera tile shows "Transcribing". Neither can be turned off.

## Acceptance

- [ ] Join works from the Panel on Meet. Smoke-test on Zoom and Teams.
- [ ] The Disclosure Notice appears in chat on every platform and fits within Meet's 500-character chat limit.
- [ ] The Panel lists the Owner's meetings with their status.
- [ ] A user who isn't the Owner or a Delegate can't see a meeting.

## Comments

**2026-11-20, resolved:** merged into integration branch `mvp-l1` from `ticket-05-panel-join`; review fixes applied in `review-fixes`. Unverified until a live call: joining real Meet, Zoom and Teams calls, and the Disclosure Notice and camera image actually showing. Both are only checked against Recall's schema.
