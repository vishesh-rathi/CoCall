# Refuse Artifact requests made in the meeting

Status: resolved
Layer: L5
Blocked by: none

## What

Any participant can ask the Agent for a deck, document or spreadsheet in meeting chat (`@CoCall make a deck`) or aloud ("Hey CoCall, make a doc of this"). The Owner can too, since the meeting can't prove who is typing. The Agent refuses upfront with fixed wording, in kind (chat or voice), and generates nothing:

"Sorry, I can't make documents, decks or spreadsheets from the meeting. Only {Owner}'s team can request those, from their CoCall panel."

- The answer engine's structured answer gains an `artifact_request` flag, so the refusal doesn't depend on the model's wording. When the flag is set, the fixed text replaces the answer. Spoken, it uses the language's version of the same sentence.
- The reason never mentions Internal Materials or the Panel's other features.
- A question *about* something mentioned in the call ("what was in the deck they showed?") is not an Artifact request.

## Acceptance

- [x] Tests: chat and voice requests in English, Hindi and Hinglish get the fixed refusal; questions about decks or documents are answered normally; nothing is queued.

## Comments

**2026-12-14, built:**
- The answer engine's structured answer has an `artifact_request` flag. When the model sets it, the answer is replaced with the fixed refusal (`answers/refusals.py`), naming the Owner's team: "Sorry, I can't make documents, decks or spreadsheets from the meeting. Only {Owner}'s team can request those, from their CoCall panel." Nothing is generated. The Owner's name comes from a new `core.meeting_lookups.OwnerName` lookup, which `main` fills from the meeting and its owner's account. An Owner with no name, or a failed lookup, becomes "the host's team", never their email.
- Spoken answers are streamed, not structured, so the model replies with exactly `[[artifact]]` the way it already replies `[[search: …]]`. The stream holds the reply back while it could still be that mark, then says the refusal in the asker's language. All 11 languages that already have voice phrases have wordings: the non-English ones are best efforts for native speakers to check. Chat refusals are always in English.
- Both prompts say a question *about* a deck or document that came up in the call is answered normally.
- Addition: the same request in the Panel's Ask gets "I can't make documents from here. Use Create Artifact on this meeting's page…" rather than a model answer.
- Tests: `tests/answers/test_artifact_refusals.py`. Chat requests in English, Hindi and Hinglish (through `ChatInvocations`) get the fixed text. A question about a deck is answered. An Owner with no name, or a failed lookup, gives "the host's team". The Panel points to the card. Voice in English, Hindi and with no language tag works, including the mark split across stream deltas. A reply that only starts like the mark is spoken as written.
