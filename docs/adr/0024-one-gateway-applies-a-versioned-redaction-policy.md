# One gateway applies a versioned redaction policy

Every model CoCall uses comes from one `llm.Gateway`, by role, already guarded (ADR 0016) and redacting (ADR 0017). What happens to each kind of identifier, for each destination and audience, and how each check fails, is declared in one typed `privacy.Policy` whose version is on every trace. Detection says what a value is; the policy says what to do with it.

- **The policy** (`app/privacy/policy.py`) is frozen Python dataclasses, not YAML:
  - an action per kind and destination: pseudonymise, redact or block. Destinations are model requests, decision requests, web searches, Sarvam keyterms and telemetry;
  - which kinds an answer may restore, per audience. For the whole meeting: phone numbers, emails and UPI ids only. In the Panel: every kind but credentials;
  - the fail mode of each check. Redaction and the answer judges (chat and spoken) fail closed; the question judge fails open, since every meeting answer still passes an answer judge;
  - a `version`, pinned by a test so no change to the policy goes unversioned.
- **The gateway** (`app/llm/gateway.py`) is built once in `app.main` and hands out models by role (`ANSWER_MEETING`, `ANSWER_PANEL`, `VOICE`, `FAST`, `ARTIFACT`, each decision gate). A role fixes the audience its answers are restored for. Nothing else constructs an adapter, and an import contract holds this.
- **Placeholders carry a per-request tag** (`<PHONE_1_k7>`), one per real value whatever its format. Only placeholders this request issued are restored; text people wrote is never rewritten. A credential's placeholder has no stored value at all.
- **Every check has a deadline.** Redaction past its deadline (2 s for speech, 10 s otherwise) fails the request; nothing is sent.
- **Telemetry passes one mask.** The Langfuse client redacts everything it exports. Each request and operation carries counts of what the guardrails did (kinds redacted, egress catches, sentences dropped, questions declined, answers held, judge latency and failures) and the policy version, never a value or a mapping.

## Why

- **Detection is not policy.** The same email is fine to restore in the Owner's Panel and wrong to repeat to a client; an Aadhaar number said in the call is still not something CoCall should post back into its chat. The engineering guide CoCall was measured against (`.scratch/review/guide.pdf`, §6) separates the two for this reason.
- **A guardrail nobody can see can't be tuned.** The moderation thresholds were measured once on an eval; their rates in real calls were only in logs.
- **One place to get it right.** `main.py` used to assemble `GuardedModel(RedactingModel(…))` by hand for each model; a new use that skipped it would leak with nothing failing. A role-based gateway makes the safe path the only path.
- **Python, not YAML.** One process and one deploy: a typed policy is checked by pyright and needs no parser or schema.

## Consequences

- A Panel Ask can still get "the escalation number in the contract"; a meeting chat answer gets the phone number but never an Aadhaar, PAN, card, bank account, passport, voter id, date of birth, SSN or IBAN, even one said aloud in the call.
- Changing what a kind does is one line in the policy plus a version bump, and shows up in every trace after it.
- The vault stays request-local memory: one process, no Redis (the guide's phase 1). A second process would need detection results stored per Transcript line rather than cached in memory.
- Delivery and the decisions behind this ADR: `.scratch/guardrails/` and `.scratch/review/guardrails-redaction-audit.md`. ADR 0016, ADR 0017, ADR 0023 and `docs/agents/architecture.md` are amended by the tickets that change the behaviour they describe.
