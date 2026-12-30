# Placeholders done right

Status: resolved
Blocked by:

Audit: B1, B2, B5, B6, E5. Decisions: Q5, Q9, Q19.

## What

All in `app/privacy/redaction.py`; the interface of `Redaction` and `Restorer` stays.

- **One placeholder per real value.** Key `_placeholders` by the value's canonical form (`_canonical`, and for a phone its national digits), not the raw text, so `+91 98765 43210`, `9876543210` and `98765-43210` share `<PHONE_n…>`. Restoring gives the first form seen.
- **Per-request tags.** Each `Redaction` draws a short random tag (`secrets`, 2 lowercase alphanumerics) and issues `<PHONE_1_k7>`. `_PLACEHOLDER` still accepts the model's variants (case, brackets or none, HTML/JSON escapes, self-closing), but `restore` maps only placeholders carrying this request's tag; any other placeholder-shaped text reads `[withheld]`. Remove `_defused` and `_inert`: people's text is never rewritten.
- **Credentials leave no value.** A credential becomes `<CREDENTIAL_n_tag>` and nothing is stored for it; restore reads `[credential withheld]` as now.
- **Invented identifiers by set lookup.** At redact time, record the canonical forms (and national-digit forms) of every value found in the inputs in a `set`. `_inspected` keeps a value the model wrote only if its canonical form is in that set; drop `_inputs` substring search and `_canonical_inputs`.
- **Stream cut outside entities.** When `Restorer` cuts a long run with no sentence end, cut before any trailing text that could be the start of a placeholder or a digit run (the last `<`/`&lt;` without a close, or a run of digits and separators at the end), not just at the last space.
- Update ADR 0017's "Placeholders, not masks" bullets to match (tags, canonical identity, no defusing, credentials unstored).

## Acceptance

- [x] Input "Order ref 1234567890123"; model output "Call +91 23456 78901" restores to "Call [withheld]" (B1, regression test).
- [x] One number in three formats is one placeholder (B2).
- [x] Text containing `<PHONE_1>` or `PHONE_1` reaches the model unchanged, and a model echoing it back does not get any real value.
- [x] A placeholder with another request's tag restores to `[withheld]`.
- [x] No credential value is reachable from a `Redaction` after `redact` (inspect its attributes in the test).
- [x] Hypothesis: for any chunking of a restored stream containing placeholders and spaced numbers, `Restorer` output equals `restore` of the whole.
- [x] Existing `tests/privacy` and `tests/llm/test_redaction.py` pass, updated only where they asserted defusing or untagged placeholders.
- [x] `./check.sh backend` passes.

## Comments

**Resolved 2026-12-19.** As specified, plus:
- A placeholder's own kind word ("PHONE" in `<PHONE_1_k7>`) acted as a context word, so a number next to a placeholder in a model's answer read as an invented phone number. Placeholders are now blanked before checking what the model wrote.
- "In the input" means equal to a found value, a number or a digit-bearing word of the redacted inputs, in canonical form (plus a long number's last 10 digits). Credentials are replaced before that set is built, so it holds none.
- The stream cut keeps back an unclosed `<`/`&lt;`, a partial entity (`&l`) and a trailing digit run.
- The Hypothesis chunking test avoids context words ("call"): a number read as a phone only because of a word several words back can legitimately differ when a 600-character run is cut between them.
