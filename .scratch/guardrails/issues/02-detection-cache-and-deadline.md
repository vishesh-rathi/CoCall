# Detection cache, deadline, cheap echo check

Status: resolved
Blocked by:

Audit: E1, E3, E4. Decisions: Q4, Q10, Q14, Q21.

## What

- **Cache detection per segment.** In `app/privacy/detection.py`, `find` splits text into lines (`\n`), looks each line up in a bounded LRU keyed by a hash of the line (`hashlib.blake2b`, never the plaintext as a key; guide §8.6), runs the analyzer only on misses, and offsets the cached spans. Lines are the unit because the Transcript, passages and web results are all built line by line, and no recognizer needs context across a newline (check this against the recognizers; any that do, such as the phone context word reach, must still see their context: if a line-wise run loses a corpus hit, fall back to the whole text for that recognizer). Bound by total cached characters (configurable, default 20 MB). The egress check (`egress.leftovers`) is not cached: it stays an independent full pass.
- **Deadline.** `llm.redaction._redacted` runs under `anyio.fail_after`: `REDACTION_DEADLINE_S` (10 s) for answers and decisions, `SPOKEN_REDACTION_DEADLINE_S` (2 s) for streams. Past it, raise `ModelError("Redaction took too long")`; nothing is sent. The thread keeps running to completion (it can't be killed); log it.
- **Cheap echo check.** In `app/llm/guardrails.py`, compute the n-gram set of `GROUND_RULES` once at import, and per request only the operation's own system text's n-grams (cache by `system` with `functools.lru_cache`, small). `GuardedStreaming` keeps a running word list and only tokenises the new chunk plus the last `ECHO_WORDS - 1` words (O(n) per stream, not O(n²)).
- **Measure event-loop lag** is ticket 04's; this ticket only records detection time per request in the existing redaction log line.

## Acceptance

- [x] The second request over the same 200k-character Transcript plus one new line spends under 20 ms in detection (benchmark test, marked slow if needed), down from ~570 ms.
- [x] Every corpus case in `tests/privacy/corpus.py` is still found with the cache on, and with the input split across lines where the corpus allows.
- [x] Cache keys contain no plaintext (test inspects the cache).
- [x] A detector that sleeps past the deadline makes the request raise `ModelError`, and the fake model receives nothing.
- [x] Echo-check tests pass unchanged; a streaming test of 5,000 words shows linear time.
- [x] `./check.sh backend` passes.

## Comments

**Resolved 2026-12-19.**
- Lines are the unit, each keyed by a blake2b hash of the line and the five words before it (Presidio's context reach), so a label on the line above still counts. A PEM block's lines are one unit. Runs of consecutive unread lines are analysed in one pass, so a cold read costs what it did; a warm 200k-character Transcript plus one line takes about 6 ms (test bound 20 ms).
- The cache bound is a module constant (`_SEEN_CHARACTERS`, 20M), not a setting: no operator needs to vary it (coding standards).
- Found on the way: a spelt-out address followed by a sentence ("anita @ globex.com. Ravi…") was never found, because the domain ran on into the next words and then failed the TLD check. The domain now ends at its last real TLD; a corpus line holds it.
- Echo check: the stream keeps only the last 12 words (the last may still be growing), so it reads each chunk once.
