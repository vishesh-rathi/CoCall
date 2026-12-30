# Guardrails and redaction: audit (19-Dec-2026)

Scope: `app/llm/{protected,guardrails,redaction,tracing,decisions,openrouter}.py`, `app/privacy/*`, `app/answers/{guardrails,moderation,engine}.py`, ADR 0016 and ADR 0017, and the earlier review in `security-llm.md`. "Ran" means reproduced with the backend venv.

## How it works today

```
answers / verifier / export / artifacts / keyterms
        │  prompt builders fence untrusted text (llm.untrusted)
        ▼
GuardedModel / GuardedStreaming      ground rules prepended; 12-word echo check on output
        ▼
RedactingModel / RedactingStreaming  per-request Redaction: Presidio + detect-secrets + own recognizers
        │                            on a normalised copy → <KIND_n> placeholders → egress re-check
        ▼                            (regex + Luhn/Verhoeff) → restore output, withhold invented ids
OpenRouterModel                      ZDR + data_collection=deny; Langfuse sees redacted text
        ▲
RedactingDecisions → OpenRouterDecisions   (state redacted only; no ZDR)

Meeting audience only (engine): question judge (decision model, fail-open) ∥ gather sources
  → model → sentence screen (machinery words, unsourced amounts, committed figures)
  → chat: answer judge (fail-closed) ; voice: no answer judge
```

The structure is sound: one choke point, protocol wrappers, an independent egress check, placeholder restore, normalisation of spoken and disguised digits, and a labelled multilingual corpus. The problems are in coverage at the edges, identity, efficiency, and a few correctness bugs.

## Correctness bugs

| # | Where | What | Evidence |
|---|---|---|---|
| B1 | `privacy/redaction.py` `_in_input` | An identifier the model made up passes as "in the input" when its canonical digits are a substring of any input (the last-10-digits form makes this likely). Input "Order ref 1234567890123"; output "Call me on +91 23456 78901" comes back unwithheld. | ran |
| B2 | `privacy/redaction.py` `_placeholder` | Placeholders are keyed by the raw text, so one number in three formats gets three placeholders (`+91 98765 43210`, `9876543210`, `98765-43210` → `<PHONE_1..3>`). The model can't tell they're the same person, which defeats the stated purpose of placeholders. | ran |
| B3 | `answers/moderation.py` `allows_question` | Sender flags are keyed by display name (`asked_by.strip().casefold()`). Renaming yourself resets the "declined twice, ignored for the rest of the meeting" rule. | code |
| B4 | `answers/engine.py` `answer` | `_search_query(question, history)` is a model call made before `_gathered` starts the question judge, so a question moderation will decline still costs a frontier/fast model call, and it isn't parallel with the judge. | code |
| B5 | `privacy/redaction.py` `Restorer.feed` | The comment says the 600-char cut is "outside any placeholder", but `rfind(" ")` can split `< PHONE_1 >` or a spaced number. Low impact: the whole-text checks usually still catch it. | code |
| B6 | `privacy/redaction.py` `_defused` | Defusing rewrites legitimate user text (`CARD_1` in a slide becomes `CARD-1`) and that change is never undone in the output. | code |

## Coverage gaps (guardrails)

| # | Gap |
|---|---|
| G1 | Spoken answers get no answer-level judge: only the regex sentence screen. Offensive or committing speech that names no figure goes out aloud. |
| G2 | The commitment check needs a figure. "We will waive the setup fee", "Yes, we confirm the deal is done", "you'll get it free of charge" all pass the screen (ran). Chat catches them only through the decision model; voice doesn't. |
| G3 | `_MACHINERY` is a short regex. "My guidelines…", "our internal notes", "the confidential deck" pass (ran). |
| G4 | The question judge fails open (judge down ⇒ answer). The answer judge fails closed. There's no single declared fail policy per check. |
| G5 | No host/guest distinction: any participant other than the asker is a valid source for a figure, so a client colleague saying "40%" aloud makes "we can do 40%" sayable. |
| G6 | No input-side prompt-injection classifier. Defence is fencing (hygiene), ground rules (prompt), and the question judge (meeting audience only). Material and web text injected into Panel answers, the Verifier, export cleaning and Artifacts aren't judged at all. |
| G7 | Echo check guards a non-secret system prompt, is bypassed by any transform, and lets up to 11 words stream out first (from the earlier review; still true). |
| G8 | Guardrail outcomes are logs only: no metrics or Langfuse scores for drops, declines, egress catches, judge latency, judge failures. You can't see the rates the thresholds were tuned for. |
| G9 | Moderation thresholds and rules are code constants. There's no versioned policy, so an eval run can't be tied to the policy it measured. |

## Coverage gaps (redaction)

| # | Gap |
|---|---|
| R1 | Decision models don't carry ZDR or `data_collection: deny` (ADR 0017 admits this). The moderation judge sees every meeting question and chat answer. |
| R2 | `RedactingDecisions` redacts `state` only. Today `instructions`/`criteria` are constants, but nothing enforces that. |
| R3 | Langfuse operation spans are redacted synchronously on the event loop (`tracing._redacted`). Fine for a question, not for an export or Artifact output. |
| R4 | No names, home addresses, or free-text secrets (a deliberate choice, ADR 0017). Worth re-checking against the guide's stance. |
| R5 | No audit trail: what kinds were redacted per request is logged, but it's not attached to the Langfuse trace or counted anywhere queryable. |

## Efficiency

| # | Cost |
|---|---|
| E1 | Every model request re-runs Presidio over the whole Transcript: about 0.57 s for 200k characters of ordinary talk, and 3.7 s when identifiers are dense (ran). A web answer pays twice (the second prompt re-sends the Transcript). The Transcript is append-only, so almost all of this is repeated work. |
| E2 | Presidio is pure-Python regex in a worker thread. `re` doesn't release the GIL, so "off the event loop" still contends with live audio for the interpreter. |
| E3 | `restore` runs full Presidio `find` on every string field of every structured answer (`_inspected`), and `is_anonymous` runs it again on web queries. |
| E4 | `GuardedModel` rebuilds the 12-gram set of the (static) system prompt on every call. `GuardedStreaming` re-tokenises everything written so far on every chunk, which is O(n²) in the stream. |
| E5 | `_in_input` scans every input text with substring search per output identifier, O(outputs × input length). A set of canonical values found at redact time makes it O(1). |

## Decisions (grilling)

### Round 1 (19-Dec-2026)

1. **Threat priority:** a hostile participant and model-made commitments first (both happen in front of the client), then vendor leakage, then injected Materials and web text.
2. **Spoken answers get an answer judge:** up to ~300 ms before the first sentence; later sentences are judged while earlier ones play, and the voice is cut on a flag.
3. **Identity:** flags and figure sources are keyed by the platform participant id, not the display name. The Owner can mark host-team participants; the default is the Owner and Delegates. Only host-team lines and shared files can back a figure that CoCall commits to.
4. **Detection cache:** a bounded in-memory cache of `find` results keyed by a hash of each Transcript line and passage. Move to stored spans only with more than one process.
5. **Placeholders by canonical value:** one placeholder per normalised value. Invented-identifier check is a set lookup of canonical values found in the inputs (fixes B1, B2, E5).

### Round 2 (19-Dec-2026), against the guide (`guide.pdf`)

7. **Policy:** one typed, versioned `Policy` in Python (frozen dataclasses): action per kind and destination (pseudonymise, redact, block), restore rules per audience, fail mode per check, `version` on every trace.
8. **Restore by recipient:** meeting-audience answers never restore Aadhaar, PAN, card, bank account, passport, voter id, DOB, SSN, IBAN ("[withheld]"); phone, email, UPI are restored. Panel answers restore everything but credentials.
9. **Credentials:** `<CREDENTIAL_n>` with no value stored anywhere.
10. **Detection deadline:** ~2 s for spoken requests, ~10 s otherwise; past it, `ModelError` and nothing is sent.
11. **Judge fail modes:** question judge fails open; answer judge (chat and voice) fails closed. Both declared in the policy.
12. **Prompt Guard 2 (86M, ONNX Runtime, CPU):** measured prototype on passages at upload, web results, and meeting questions. Flagged passage or web result left out of meeting answers; flagged question declined without the remote judge. Adopt only if recall ≥ current judge and false flags ≤ 2% on ordinary Hinglish.
13. **Telemetry:** one Langfuse `mask` hook replaces the hand-written `_redacted`. Every guardrail decision recorded on the trace as counts: kinds found, egress catches, sentences dropped, questions declined, answers held, judge latency and failures, policy version.
14. **Where detection runs:** worker thread plus cache; measure event-loop lag; move to a warmed process pool only if p99 lag > ~50 ms during live audio.
15. **Names, addresses, health details:** stay unredacted (ADR 0017); add the guide's point as a known residual risk.
16. **Module shape:** `app/privacy` stays detection and transformation; one `llm.Gateway` replaces the three `protected_*` functions, hands out guarded models by role and applies the policy. Domain checks stay in `answers`.
17. **Per-kind evaluation:** precision and recall per kind, with floors: 100% for credentials, cards, Aadhaar and bank accounts; ≥95% recall and ≥98% precision for the rest. Add cases for streaming boundaries, detector failure or timeout, unauthorised re-identification, and nested JSON.

### Round 3 (19-Dec-2026)

18. **Slow spoken judge:** sentence 1 waits up to 300 ms, then up to ~1.5 s total; no verdict ⇒ "I don't have that to hand, sorry." Later sentences are judged while earlier ones play; one still unjudged holds the voice up to the same limit.
19. **Per-request tagged placeholders** (`<PHONE_1_k7>`): only issued tags are restored; people's text is never rewritten (replaces `_defused`, fixes B6).
20. **Regex sentence checks stay narrow** as a cheap first pass; the answer judge handles phrasing; every miss becomes an eval row.
21. **Echo check kept, made cheap:** ground-rule n-grams computed once; streams check only new words.
22. **Text to Sarvam TTS** may hold phones, emails, UPI ids: accepted, recorded in ADR 0017's "Not redacted".
23. **Decision models** send the same provider preferences (ZDR, `data_collection: deny`), pinned by a test; if the endpoint rejects them, record it in ADR 0017.
24. **Cost guardrails** (review F2) stay separate work.

### Round 4 (19-Dec-2026)

25. **Owner's Side** is the term for the Owner, Delegates and participants marked as speaking for them (`GLOSSARY.md`).
26. **Docs:** ADR 0024 for the policy and gateway. ADR 0016, 0017, 0023 and `docs/agents/architecture.md` are amended by the tickets that change the behaviour they describe, so they never describe unbuilt code.
27. **Delivery:** `.scratch/guardrails/spec.md` and tickets 01–08.
