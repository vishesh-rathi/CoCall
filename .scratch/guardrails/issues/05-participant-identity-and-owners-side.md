# Participant identity and the Owner's Side

Status: resolved
Blocked by:

Audit: B3, G5. Decisions: Q3, Q25. Needs a Panel design decision (where the marking lives), hence ready-for-human.

## What

- **Identity is the platform participant id.** Moderation flags (`answers.moderation.Moderation._flags`) and the asker exclusion in `engine._meeting_sources` key by the Recall participant id of the sender, not the display name. Chat Invocations carry the sender's participant id (Recall's `participant_events.chat_message` has it); voice Invocations carry the speaker's. Where the two must be compared (a chat asker against Transcript lines), compare ids.
- **The Owner's Side.** A per-meeting set of participant ids, stored (new table or column, Alembic migration). Defaults to the Owner's and Delegates' participants once they are matched; the Owner and Delegates can mark or unmark any participant in the Panel's participant list.
- **Figures a commitment may rest on** (`answers.guardrails.source_figures` via `engine._meeting_sources`): only lines said by the Owner's Side (excluding the asker), Shareable passages and web results. Lines from other participants no longer back an amount, discount or committed figure.
- Moderation prompts say "the Owner's side" instead of "the host's team" (`DECLINED` and the `_SETTING` text), matching `GLOSSARY.md`.
- Update ADR 0016 ("Meeting answers are screened…") for the Owner's Side rule.

## Acceptance

- [x] A sender who renames themselves after two declined questions is still declined without asking the judge.
- [x] A client participant saying "40% discount" does not make "we can do a 40% discount" sayable; the same line from an Owner's Side participant does.
- [x] The Owner can mark and unmark a participant in the Panel; the change applies to the next answer.
- [x] `./check.sh` passes.

## Comments

**Resolved 2026-12-19.** Decisions taken with the user:
- The marking lives in the Panel's Talk time card: an "Our side" switch per speaker (not the Agent), for the Owner and Delegates. Speakers are grouped by participant key, so a rename keeps one row under the latest name.
- Default: with nobody marked, anyone's lines but the asker's back a figure (no change for meetings where nobody marks anyone). Once anyone is marked, only marked participants' lines do. Matching the Owner's own participant automatically is left out: the bridge gives no reliable link from a participant to a CoCall account.
- The decline line clients see keeps "the host's team"; "Owner's Side" is the term in code and docs only.

What changed:
- `allows_question(..., asker=key)` keys flags by participant key (by name only for an Ask from the Panel, which has no participant). `Answers.answer/spoken(..., asker=)`; chat and voice Invocations pass the sender's or speaker's key.
- `_meeting_sources` takes the Owner's Side and the asker's key. `Answers(owners_side=MeetingRepository.owners_side)`, read once per answer while sources are gathered.
- `meeting_owners_side` table (migration 0026), `PUT /api/meetings/{id}/owners-side/{key}` `{on}`, `owners_side` on the meeting view, `speaker_key` on each Utterance.
- Tests: a renamed sender stays declined without asking the judge; a renamed asker's own figure is still no source; a client's 40% backs nothing once the Owner's Side is marked, and backs it again when said by a marked participant; the API marks and unmarks; the card marks, unmarks, reports a failure and keeps one row per participant.
