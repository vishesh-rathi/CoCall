# Vendors behind ports, chosen in one place

CoCall buys its models, speech, meeting bots, retrieval, web search and sign-in from other companies, and prices, credits and terms change. Replacing one must be a small, local change.

- **`app.providers` is the only module that names a vendor.** It builds each one and lists the settings it needs in production. Every other module asks for a capability through a protocol of its own. An import contract holds this.
- **Language models are chosen by `LLM_PROVIDER`** (this widens ADR 0008). One adapter, `llm.openai_compatible`, speaks OpenAI's chat completions to every provider. What differs between them (address, key, how reasoning is asked for, extra parameters) is one row in `llm.providers`. `custom` needs no code: an address and a key.
- **Structured output has two modes.** `json_schema`, enforced by the provider, is the default. `json_object` puts the schema in the prompt, for models that can't be held to one. Both validate the answer and raise `ModelError` if it doesn't fit.
- **Decision gates work without a decision model.** Only OpenRouter serves those (ADR 0011). Elsewhere `PromptedDecisions` asks `LLM_FAST_MODEL` for a probability.
- **Model defaults belong to OpenRouter.** With another provider, the app refuses to start until every model and effort is set, rather than fail in a meeting.

## Why

- **One client, not one per provider.** The differences are data. A class each would repeat the timeouts, retries, tracing and error handling.
- **No selector where there is one vendor.** Speech, bridge, retrieval, search and sign-in have one implementation each, so a setting to choose between them would choose nothing. The second one brings its own setting.

## Consequences

- **Privacy no longer follows from the code alone.** OpenRouter is told in every request to route only to providers that keep nothing (ADR 0017). Other providers have no such parameter here, so it rests on your plan's terms; the app logs a warning at startup. Redaction still applies to all of them.
- The gates' thresholds were measured on decision models. A language model's own estimate is not calibrated: measure again with `backend/evals`.
- Vendor names stay in stored columns (`clerk_user_id`), the ingest path (`/recall/realtime`), and settings that belong to one vendor. Replacing Clerk also means the frontend, which uses its SDK, and moving accounts to the new service's user ids.
