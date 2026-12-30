# Policy and gateway, restore by recipient

Status: resolved
Blocked by: 01

Audit: G4, G9, R1, R2. Decisions: Q7, Q8, Q11, Q16, Q23. ADR 0024.

## What

- **`privacy.Policy`** (`app/privacy/policy.py`): frozen dataclasses, typed, no YAML.
  - `version: str` (start at `"1"`; bump on any change, with a test pinning it so a change can't be silent).
  - `actions: Mapping[tuple[Kind, Destination], Action]`, `Action` = `PSEUDONYMISE | REDACT | BLOCK`, `Destination` = `MODEL | DECISION | WEB_SEARCH | KEYTERMS | TELEMETRY`. Defaults reproduce today's behaviour: pseudonymise every kind to models and decisions, credentials redacted (no value, ticket 01); any identifier blocks a web search or a keyterm (today's `is_anonymous` and keyterm filter).
  - `restorable: Mapping[Audience, frozenset[Kind]]`: for the whole meeting, phone, email, UPI only; for the Panel, every kind but credentials (Q8).
  - `fail_modes: Mapping[Check, FailMode]`: `REDACTION: CLOSED`, `QUESTION_JUDGE: OPEN`, `ANSWER_JUDGE: CLOSED`, `SPOKEN_JUDGE: CLOSED` (Q11, ticket 06), read by the code that runs each check.
  - `Audience` moves from `answers` to `core` or `privacy` (wherever the import contracts allow; `privacy` may import only `core`).
- **`Redaction.restore(text, audience)`**: a kind not restorable for the audience reads `[withheld]`. Callers pass the audience; the Gateway knows it from the role.
- **`llm.Gateway`** (`app/llm/gateway.py`) replaces `protected`, `protected_streaming`, `protected_decisions`. Built once in `app.main` from settings, the policy, the Langfuse client and optional fakes; hands out models by role: `gateway.model(Role.ANSWER_MEETING)`, `…ANSWER_PANEL`, `FAST`, `ARTIFACT`, `gateway.streaming(Role.VOICE)`, `gateway.decisions(Role.CLAIM_GATE)` and so on. Each comes already guarded and redacting, with its audience fixed. `main.py` no longer hand-assembles wrappers; the three `protected_*` functions are deleted.
  - Add an import-linter contract: only `app.llm.gateway` and `app.llm` internals may construct `OpenRouterModel` / `OpenRouterDecisions`; `app.main` constructs only the `Gateway`.
- **Decisions redact everything.** `RedactingDecisions` redacts `instructions` and every `criteria` value too, not just `state` (R2).
- **ZDR on decisions.** Send `{"provider": {"data_collection": "deny", "zdr": true}}` in the decisions request body. If the alpha endpoint rejects it (try it once against OpenRouter in development and record the result in Comments), leave it out and record that in ADR 0017. A test pins the body either way.
- Moderation and Gates read their fail mode from the policy instead of hard-coding it.
- Update `docs/agents/architecture.md` (the `llm/` and Guardrails sections) and ADR 0017's "Where" bullets.

## Acceptance

- [x] An Aadhaar said in the Transcript, asked about in meeting chat, comes back "[withheld]"; the same question as a Panel Ask gets the number.
- [x] A phone number asked about in meeting chat is restored.
- [x] `grep -rn "protected(" backend/app` finds nothing; `lint-imports` enforces the new contract.
- [x] A decision request's `instructions` and `criteria` reach the fake decisions model redacted.
- [x] The decisions request body test pins the provider preferences (or their documented absence).
- [x] Changing the policy without changing `version` fails a test.
- [x] `./check.sh` passes.

## Comments

**Resolved 2026-12-19.**
- ZDR on decisions: OpenRouter's alpha decisions endpoint accepted `{"provider": {"data_collection": "deny", "zdr": true}}` for `liquid/d1.3-ultra` and `google/gemini-decision-2` (HTTP 200, same answers as without). It is sent on every decision request, and `tests/llm/test_decisions.py` pins the body.
- `Answers` takes a `meeting_model` (the Gateway's `ANSWER_MEETING`) beside its Panel `model`; the Verifier, exports and Materials use Panel or fast roles.
- `privacy.is_anonymous` became `privacy.may_go(text, destination)`, which reads BLOCK from the policy; the keyterm filter uses it too.
- Fail modes from the policy cover the three Verifier gates as well (`CLAIM_GATE` open, `WEB_GATE` and `SUBJECT_GATE` closed), as today.
