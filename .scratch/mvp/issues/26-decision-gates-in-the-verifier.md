# Decision gates around Claim spotting; live and post-call checks

Status: done
Layer: L3a
Blocked by: 25 (done)

## What

Wire ADR 0011 into the Verifier (ticket 17) using the models chosen in ticket 25.

- **Decision model interface.** Add a small decision-model interface beside `llm.Model`. A call takes a state and named questions and returns typed probabilities. One adapter: OpenRouter's decisions endpoint (`backend/evals/decision_models/decisions.py` shows the request and response shapes).
  - Ticket 25 chose `liquid/d1.3-ultra` for call 1 (threshold 0.2) and `google/gemini-decision-1` for call 2 (Web-eligible at 0.9); call 2 has since moved to `google/gemini-decision-2` at the same 0.9 (ticket 25 update). Each call's model and threshold is its own setting.
  - Use the question wording from `backend/evals/decision_models/score.py`, which is what was measured.
- **Call 1, per Utterance:** with the previous few Utterances as context, ask "does this contain a factual claim?". Below the threshold, stop: no spotter call.
- **Spotter (unchanged role):**
  - Splits the Utterance into Claims and rewrites each as a self-contained English sentence.
  - It now also marks whether each Claim contains a number, date or named thing.
  - The Claim definition follows the revised glossary, so general facts count.
- **Call 2, per Claim:** asks for one of `confidential`, `public_checkable` or `not_checkable`.
  - Only `public_checkable` at or above the threshold makes the Claim **Web-eligible**.
  - That flag is stored with the Claim. A failed or timed-out call means not Web-eligible.
  - `not_checkable` Claims are never searched on the web, but are still judged against the Materials, which may contradict them (amended 2026-12-04: the model is asked whether the web can check a Claim, not whether anything can).
- **Live vs post-call:**
  - Checkable Claims with a number, date or named thing are judged straight away.
  - The rest are judged in a post-call pass when the Meeting ends.
  - The Panel shows Verdicts from both, catching up the same way.
- **Meetings without Materials:** today the Verifier skips them. From now on they still spot Claims, because web checks (ticket 29) may apply. Until then they spot nothing, so model calls stay at zero.

## Acceptance

- [x] Chit-chat below the call-1 threshold makes no spotter call.
- [x] A Claim call 2 scores below the threshold, or a failed call 2, is never Web-eligible.
- [x] Claims with a number, date or named thing get live Verdicts. Others get Verdicts after the Meeting ends.
- [x] Switching decision model is a settings change.

## Comments

**2026-12-01: implemented**

Implemented the `llm.DecisionModel` interface with an OpenRouter adapter, `verifier/gates.py` (worded as measured in ticket 25), the spotter's `specific` flag, the post-call pass, and spotting in meetings without Materials when web checks are on.
- **Settings:** `CLAIM_DECISION_MODEL`, `CLAIM_THRESHOLD`, `WEB_DECISION_MODEL`, `WEB_THRESHOLD`.
- **Failure handling:** a failed call 1 lets the Utterance through; a failed call 2 keeps the Claim off the web.
- **Known gap:** the post-call pass runs when `Meetings` sees the call end. If the backend restarts between the call ending and that moment, those Claims stay unjudged.
