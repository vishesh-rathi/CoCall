# Guardrails and redaction, production grade

Status: ready-for-agent

Vocabulary follows [GLOSSARY.md](../../GLOSSARY.md). The audit, its evidence and every decision with its question are in [.scratch/review/guardrails-redaction-audit.md](../review/guardrails-redaction-audit.md); the guide it was measured against is [.scratch/review/guide.pdf](../review/guide.pdf). The structural decision is [ADR 0024](../../docs/adr/0024-one-gateway-applies-a-versioned-redaction-policy.md).

## Goal

Keep what already works (one choke point, Presidio plus CoCall's recognizers on normalised text, placeholders restored in answers, an independent egress check, ZDR routing), and close the gaps the audit found:

1. **In front of the client:** the Agent never speaks or posts an unchecked commitment, offensive reply or recital of its rules, by chat or by voice.
2. **Correct placeholders:** one per real value, only ones CoCall issued are restored, credentials never stored, invented identifiers always withheld.
3. **Restore by recipient:** high-risk identifiers never go back into an answer for the whole meeting.
4. **One declared policy:** what happens to each kind, for each destination and audience, how each check fails, and its version on every trace.
5. **Cheap:** the Transcript is scanned once per line, not once per request; every check has a deadline.
6. **Visible:** every guardrail decision is counted on its trace, never with a value.
7. **Measured:** precision and recall per kind, with floors, and the guide's adversarial cases.

## Priorities (threat model)

1. A hostile participant, and commitments or figures the model makes up. Both happen in front of the client, under the Owner's name.
2. Data leaking to vendors (model providers, Sarvam, TinyFish, Langfuse).
3. Instructions hidden in Materials or web pages.

## Out of scope

- Per-account cost limits (security review F2): separate work.
- Redacting names, addresses or health details (ADR 0017 stands; recorded there as residual risk).
- A separate guardrail service, Redis vault or LiteLLM gateway: one process, request-local vault (guide phase 1).

## Tickets

| # | Ticket | Blocked by | Status |
|---|---|---|---|
| 01 | [Placeholders done right](issues/01-placeholders-done-right.md) | | ready-for-agent |
| 02 | [Detection cache, deadline, cheap echo check](issues/02-detection-cache-and-deadline.md) | | ready-for-agent |
| 03 | [Policy and gateway, restore by recipient](issues/03-policy-and-gateway.md) | 01 | ready-for-agent |
| 04 | [Telemetry through one mask, guardrail counts](issues/04-telemetry-mask-and-counts.md) | 03 | ready-for-agent |
| 05 | [Participant identity and the Owner's Side](issues/05-participant-identity-and-owners-side.md) | | ready-for-human |
| 06 | [A judge for spoken answers](issues/06-spoken-answer-judge.md) | 03 | ready-for-agent |
| 07 | [Detection measured per kind](issues/07-detection-measured-per-kind.md) | | ready-for-agent |
| 08 | [Prompt Guard 2 prototype](issues/08-prompt-guard-prototype.md) | 03 | ready-for-agent |

01, 02, 05 and 07 can run in parallel.
