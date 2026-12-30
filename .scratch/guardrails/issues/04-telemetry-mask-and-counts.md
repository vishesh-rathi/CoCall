# Telemetry through one mask, guardrail counts

Status: resolved
Blocked by: 03

Audit: G8, R3, R5, E2. Decisions: Q13, Q14.

## What

- **One mask.** Build the Langfuse client in `llm.langfuse_from_settings` with `mask=` set to a function that redacts every string in what it is given (one `Redaction`, `Destination.TELEMETRY` from the policy, cached detection from ticket 02). Remove `tracing._redacted` and its calls; `Generation` and `LangfuseTracer` pass values as they are. Model inputs are already redacted, so the mask finds nothing new there; it is the guarantee for everything else (operation inputs and outputs, metadata, error messages).
- **Guardrail counts on the trace.** Each request's generation metadata carries `policy_version`, `redacted` (count per kind), `egress_caught` (count per kind) and `redaction_ms`. Each operation span carries, where they happen: `sentences_dropped` (per reason), `question_declined`, `answer_held`, `judge_ms`, `judge_failed`. Never a value, a placeholder mapping or a sentence.
- **Langfuse scores** for the rates worth charting: `guardrail.sentence_dropped`, `guardrail.question_declined`, `guardrail.answer_held`, `guardrail.egress_caught` as numeric scores on the trace, so the dashboards can show rates per day.
- **Event-loop lag.** A lifespan task samples `loop.time()` drift every 100 ms during live meetings and logs p50/p99 per minute (and reports it as a Langfuse event if tracing is on). If p99 exceeds 50 ms during live audio in L-acceptance runs, open a follow-up ticket to move detection to a warmed process pool (Q14). Not before.
- Update ADR 0023 ("These are redacted in `llm.LangfuseTracer`" becomes "every export passes one mask").

## Acceptance

- [x] A test with a fake Langfuse exporter sees no identifier from a Transcript line, an operation input, an error message or metadata.
- [x] A meeting chat answer whose sentence is dropped produces a trace whose span carries `sentences_dropped` and a `guardrail.sentence_dropped` score.
- [x] Every generation carries `policy_version`.
- [x] The lag sampler logs once a minute and costs < 0.1% CPU idle.
- [x] `./check.sh` passes.

## Comments

**Resolved 2026-12-19.**
- The mask is `privacy.masked`, set as Langfuse's `mask`. A string redaction produced lately (a hash in a bounded set) passes as it is, so a model request's 200k-character prompt isn't read a second time on the event loop; measured, that read cost about 140 ms. `status_message` isn't covered by Langfuse's mask, so `Generation.failed` masks it itself.
- `Redaction` now builds its "seen in the input" index only when something is first restored, so a redaction that is never restored (telemetry) costs detection and the egress check only.
- Generation notes travel from the redacting wrapper to the adapter in a context variable (`llm.tracing.noted`), set around the await only; a stream sets it around its first chunk, when the adapter's generation starts.
- Operation counts, notes and scores go through `core.tracing.current()`; outside an operation they do nothing.
- Lag sampling is every 500 ms, not 100 ms: on this Mac each asyncio wake-up costs about 0.25 ms of CPU, so 10 Hz cost 0.25% of a core idle (a bare `sleep(0.1)` loop costs the same), over the 0.1% budget; 2 Hz measured 0.06%. It isn't reported as a Langfuse event: a trace a minute would be noise beside the operations, and the log line carries it.
