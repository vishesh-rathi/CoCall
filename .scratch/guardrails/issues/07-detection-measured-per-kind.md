# Detection measured per kind

Status: resolved
Blocked by:

Audit: guide §9. Decisions: Q17.

## What

- **Per-kind report.** `tests/privacy` computes true positives, false positives and false negatives per `Kind` over the labelled corpus (`corpus.py`), and prints a table on failure.
- **Floors.** Recall 100% for `CREDENTIAL`, `CARD`, `AADHAAR`, `BANK_ACCOUNT`. Every other kind: recall ≥ 95%, precision ≥ 98%. The ordinary-talk lines must still trip nothing.
- **Grow the corpus** where a kind has too few lines to measure (at least 20 positive lines per kind, English, Hindi and Hinglish, with transcription quirks), keeping it synthetic.
- **The guide's missing cases** as tests:
  - streaming boundaries: an identifier and a placeholder split at every chunk position through `RedactingStreaming`;
  - detector failure: a detector that raises sends nothing (fails closed); a detector that hangs is ticket 02's deadline;
  - unauthorised re-identification: placeholders from another request, invented placeholders, placeholders in every escaped form, a kind not restorable for the audience (after ticket 03, until then skip with a reason);
  - nested JSON: a structured answer whose identifiers sit in lists of dicts is restored and inspected everywhere.

## Acceptance

- [x] `./check.sh backend` runs the per-kind floors and fails with the per-kind table when one is missed.
- [x] Each kind has at least 20 positive corpus lines.
- [x] The four case groups above exist and pass (re-identification by audience may be skipped until 03 lands).

## Comments

**Resolved 2026-12-19.**
- Corpus: 316 positive lines added; every kind has at least 20 positive lines (all 17 kinds; CRYPTO_WALLET and VOTER_ID had none). Values are synthetic and pass each kind's checksum (Luhn, Verhoeff, IBAN mod 97, base58check), said in English, Hinglish, Hindi in Devanagari, with grouping and digit-script quirks. 8 near-miss ordinary lines guard the fixes below.
- `test_each_kind_is_found_above_its_floor_and_ordinary_talk_left_alone` replaces the overall-recall test; on failure it prints the per-kind table and every miss and false alarm. Today every kind is at 100% recall and 100% precision on the corpus.
- The bigger corpus found five gaps, fixed in `detection`:
  - bank accounts and passports after a Devanagari context word ("मेरा अकाउंट नंबर …", "पासपोर्ट नंबर …") were missed: context words added;
  - Bitcoin addresses came out as CREDENTIAL (the random-token shape, which outranks every kind): a checksum-validated wallet at exactly the same span now wins, as nothing of the token is left behind;
  - "token xoxb-….", the Authorization-header pattern took the sentence's full stop: it can't end in ".";
  - "verification code is 482 913" was missed: a code may follow "is"/"hai", and be said in two groups of three.
- The warm one-line-longer benchmark went from 16 to 22 ms with the corpus's shorter lines (3,784 lines in 200k characters). `_lead`'s character-by-character Python scan was two-thirds of it; it now matches five words on the reversed reach with one regex (checked equal to the old scan on 20,000 random strings, Unicode spaces included). Back under 20 ms.
- Redaction that raises now fails closed as `ModelError` (it surfaced as a bare exception before) and logs only the exception's type.
- The four guide case groups are in `tests/llm/test_redaction.py`.
