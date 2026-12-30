# Create Artifact card in the Panel

Status: resolved
Layer: L5
Blocked by: 38

## What

- A Create Artifact card on the meeting page for the Owner and Delegates, during and after the call:
  - **Type:** Document / Spreadsheet / Deck, with only Document enabled.
  - **What should it be?** Required, up to 500 characters, with a counter.
  - **Length:** Short / Standard / Detailed, each with its approximate page count.
  - **Use:** ☑ Transcript so far, ☑ Shareable Materials, ☐ Internal Materials. At least one must be ticked.
  - **Create**, disabled while the request is in flight or another Artifact is in progress. Shows the 409 and 429 reasons as finished copy.
- The list of the meeting's Artifacts: title, requester, time, status live from the websocket (Queued, Writing, Ready, Failed with its reason), Unsupported Figure count, Internal warning, and Download for each Version, newest first.
- The AI disclaimer beside the card (ADR 0016). Matches the existing Panel look, measured for contrast in both themes.

## Acceptance

- [x] Component tests: validation, disabled states, live status changes, Versions listed, download link.
- [x] Checked by eye in both themes.

## Comments

**2026-12-14, built:**
- `components/artifacts/ArtifactsCard.tsx` sits in the meeting page's side column, above Materials, during and after the call:
  - **Type** is a segmented control with Spreadsheet and Deck shown but disabled ("Coming soon"). `SegmentedControl` gained disabled options, which arrow keys skip.
  - **What should it be?** has a 0/500 counter.
  - **Length**: Short / Standard / Detailed, with "About 1 / 3 / 6 pages" under it.
  - **Use**: Transcript so far and Shareable Materials are ticked; Internal Materials is unticked. Ticking Internal shows a note to review before sending.
  - **Create** is disabled until it says what to make and something is ticked, while sending, and while any Artifact of the meeting is being written. A line says why.
  - The backend's 409 and 429 reasons show in the card.
- Each Artifact shows its title (the request until written), requester and time, and the Internal warning. Each Version is listed newest first, with its status live (Queued, Writing, Ready, or Failed with its reason), "N figures to check, flagged in the file", the Revision's change, "Drew on a removed Material", and Download. There's a Revise box when `revisable`, Delete (Trash or permanently, through the shared `ConfirmDelete`), and the shared Trash list. The AI note sits at the foot of the card.
- Live updates: `useLiveTranscript` keeps each pushed Artifact by id, the newest copy of each (Versions only move forward, so more Versions, or the latest further along, wins). It counts each `subscribed`, and `useArtifacts` lists again after every (re)subscription. A push never listed joins the list. One moved to the Trash in this tab isn't brought back by an older push.
- Checked by eye on a temporary preview route with sample data, removed since. In dark and light themes, every enabled text measured at least 5.18:1 (dark) and 5.56:1 (light); the lowest is the red "Failed" line.
- Tests: `components/artifacts/ArtifactsCard.test.tsx` covers the fields and defaults, validation and disabled states, sending the request and statuses changing live, an older push never undoing a newer status, a refused Create, Versions listed newest first with failures, Revisions and removed Materials, revising, Trash and restore, and re-listing on resubscribe. `lib/artifacts.test.ts` covers the merge rules.

- 14-Dec-2026, after the first runs: the card grew with every Artifact and pushed the meeting's details out of reach, inside a side column that scrolled as one. The side column is now a tabbed `SidePanel` (Overview, Artifacts, Materials, Corrections), each tab scrolling under a fixed tab bar; Artifacts are one row each, opening to their Versions, with New opening the form in a dialog and Revise and Delete in each row's menu. Lengths read "Up to 1 / 3 / 6 pages": a ceiling, enforced in drafting (ADR 0019).
