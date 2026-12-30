# Verifier: Claim spotting and Verdicts against Materials

Status: resolved
Layer: L3
Blocked by: 12

## What

For meetings with Materials, every stored Utterance goes to the Verifier in the background (never delaying the Transcript):

1. **Claim spotting** (a cheap, fast model, `LLM_FAST_MODEL`): the Utterance, with the few before it for context, yields its Claims: verifiable statements of fact, not opinions, plans or hypotheticals.
2. **Verdict** (the frontier model, all Materials in context, cached): Supported, Contradicted or Unverifiable, citing the Material and a verbatim quote from it.
3. **Guards against false Corrections:** a Contradicted Verdict becomes a Correction only if the model is confident *and* its quote is found in that Material's text. Anything else is downgraded to Unverifiable. Supported likewise needs a quote that is really there.

Verdicts are stored with their Utterance and pushed live to the Panel. Deleting the meeting deletes them.

## Acceptance

- [ ] A Claim contradicted by a Material yields a Correction citing it; a matching one is Supported; an opinion yields nothing.
- [ ] A Contradicted Verdict whose quote isn't in the Material never becomes a Correction.
- [ ] Meetings without Materials make no Verifier model calls.

## Comments

**2026-11-21, resolved:** built on `mvp-l1` (uncommitted), with tests against real Postgres and faked model, Recall and Sarvam. Not yet tried on a real call: that is ticket 19.

**2026-12-01:** judging against all Materials in context is superseded by ADR 0010 and ticket 27 (Findings from retrieved passages); decision gates around the spotter come in ticket 26 (ADR 0011); the Claim definition now includes general facts (GLOSSARY.md).
