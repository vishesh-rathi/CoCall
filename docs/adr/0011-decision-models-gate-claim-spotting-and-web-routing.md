# Two decision-model calls gate Claim spotting and decide what may reach the web

Most Utterances contain no Claim, and some Claims must never leave our systems even when their topic is public ("Infosys is about to sign with us"). Decision models (Liquid d1.3-ultra, Gemini Decision 1, Sarvam Prism) return calibrated probabilities instead of text for a fraction of a cheap LLM's price, so they do the yes/no work and the LLM only does the writing:

1. **Decision call 1, per Utterance:** does it contain a Claim? If not, stop.
2. **The spotter (cheap LLM)** splits the Utterance into Claims and rewrites each as a self-contained English sentence. A decision model cannot write text, so it gates the spotter rather than replacing it.
3. **Decision call 2, per rewritten Claim:** confidential or about this deal and its people / public and checkable on the web / not checkable. Only "public and checkable" at probability 0.9 or more makes it a Web-eligible Claim. Confidentiality is judged on the Claim itself, not its topic, and doubt means Materials only.
4. Every Claim, `not_checkable` included, is searched in Meeting Materials, which is private and cheap. Web-eligible Claims are searched on the web in parallel (ADR 0012).

A decision model cannot know what the Materials contain, so "is this in the documents?" is answered by retrieval, not by a classifier.

## Consequences

- Both calls are chosen by measurement: d1.3-ultra and Gemini Decision 1 through OpenRouter's decisions endpoint, Prism through Sarvam's own `/v2/systemone` (not on OpenRouter). The test set is the L3 scripted call plus a real Hinglish Transcript, and the winner is the one that misses fewest Claims on code-mixed speech. None publishes Hinglish results except Prism, whose Indic answers are less often confident.
- Call 1 should drop only obvious chit-chat: a missed Claim can never be caught later, while a false positive costs one spotter call.
- Live, only Claims with a number, date or named thing are judged straight away; the rest are judged in a post-call pass.
- **Chosen (ticket 25, 2026-12-01):** Liquid d1.3-ultra for call 1 at threshold 0.2, Gemini Decision 1 for call 2 at 0.9, both through OpenRouter's decisions endpoint. Liquid had the widest call-1 margin (no Claim below 0.39); Gemini kept every confidential Claim at 0.06 or below. Sarvam Prism missed the most Claims and was dropped, so there is no Sarvam decision adapter.
- **Call 2 moved to Gemini Decision 2 (2026-12-18):** Google says Decision 2 isn't a drop-in swap for thresholds, so ticket 25's set was re-scored. At 0.9 it leaks no confidential Claim (highest 0.28) and clears 55 of 56 public Claims, against Decision 1's 51, with median latency down from 560 to 390 ms at the same price. Any threshold from 0.28 to 0.92 gives the same result, so 0.9 stays.
- **A third call guards Corrections (ADR 0020, 2026-12-18):** before a contradiction from the Materials becomes a Correction, Gemini Decision 2 checks that the quote is about the same plan, product and period as the Claim.
