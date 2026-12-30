# Language models through OpenRouter, with structured output

_Widened by ADR 0025: OpenRouter is the default provider, chosen by `LLM_PROVIDER`._

Every language-model call goes through OpenRouter, using the OpenAI SDK pointed at OpenRouter's OpenAI-compatible API. One key reaches every frontier and cheap model, so changing model is a change to `LLM_MODEL`, not a new adapter. This replaces the first adapter, which called Anthropic directly.

Each call asks for a pydantic schema (`chat.completions.parse`, strict JSON schema), and OpenRouter is told to route only to providers that honour every parameter. A refusal, a cut-off answer, or an answer outside the schema is a `ModelError`, never a guess. Callers still check what the schema can't express, such as figures staying exactly as spoken in an exported Meeting Transcription.

## Consequences

- Only models whose providers support structured output can be used.
- OpenRouter adds a hop and its own uptime to every model call.
