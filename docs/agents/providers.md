# Switching a provider

See ADR 0025 for why it is built this way.

## Language models: settings only

In `.env`, set `LLM_PROVIDER`, its key, and every model and effort, as model ids differ by provider:

```
LLM_PROVIDER=gemini
GEMINI_API_KEY=...
LLM_MODEL=...
LLM_EFFORT=low
ANSWER_LLM_MODEL=...
ANSWER_LLM_EFFORT=low
LLM_FAST_MODEL=...
ARTIFACT_LLM_MODEL=...
```

| `LLM_PROVIDER` | Key | Notes |
| --- | --- | --- |
| `openrouter` | `OPENROUTER_API_KEY` | The default, and the only one with decision models and enforced zero data retention |
| `gemini` | `GEMINI_API_KEY` | Gemini 4 models mostly refuse the `minimal` effort. The unpaid tier's terms let Google use and review prompts |
| `nvidia` | `NVIDIA_API_KEY` | Efforts differ by model. If a model ignores or refuses the schema, set `LLM_STRUCTURED_OUTPUT=json_object` |
| `meshapi` | `MESHAPI_API_KEY` | Its docs don't say whether it enforces a JSON schema; if not, `LLM_STRUCTURED_OUTPUT=json_object` |
| `custom` | `LLM_API_KEY` | Any other OpenAI-compatible service, at `LLM_BASE_URL` |

- An empty effort sends none, for models that don't reason or refuse the parameter.
- `VOICE_LLM_MODEL`, if set, must be the new provider's too.
- **Decision gates** (`DECISION_PROVIDER`): `auto` uses OpenRouter's decision models with OpenRouter, and otherwise `LLM_FAST_MODEL`. `openrouter` keeps them there whatever `LLM_PROVIDER` is, and needs its key. With `llm`, the `*_DECISION_MODEL` settings are ignored; measure the thresholds again (`backend/evals`).
- **Before real meetings**, check that the plan's terms promise no retention and no training (ADR 0017). Free tiers rarely do.

A provider worth naming, or that needs parameters of its own, is three edits: its name in `LlmProviderName` and its key in `Settings` (`app/core/config.py`), and a row in `_provider` (`app/llm/providers.py`).

## Every other vendor: one package, one line

1. Write `app/<vendor>/`, satisfying the protocol below. Raise the protocol's own errors.
2. Add its settings to `Settings` and `.env.example`.
3. Return it from the function in `app/providers.py`, and list its required settings in `required_settings`.
4. Add the package to the import contracts in `backend/pyproject.toml` and to `AREAS` in `app/core/logs.py`.

| Job | Function in `app.providers` | Protocol | Today |
| --- | --- | --- | --- |
| Meeting bots | `meeting_bridge` | `meetings.MeetingBridge` | `recall.RecallClient` |
| Reading their stream | `bridge_messages` | `bridge.BridgeMessages` | `recall.RecallMessages` |
| Speech to text | `recognition` | `speech.Recognition` | `sarvam.stt.SarvamPool` |
| Telling a text's language | `language_of` | `speech.LanguageOf` | `sarvam.language_id` |
| Latin-script text | `transliterator` | `transcript.code_mixing.Transliterator` | `sarvam.transliteration` |
| Text to speech | `synthesis` | `voice.Synthesis` | `sarvam.tts.TtsPool` |
| Retrieval over Materials | `knowledge_base` | `materials.KnowledgeBase` | `aws.BedrockKnowledgeBase` |
| Artifact files | `artifact_files` | `artifacts.ArtifactFiles` | `aws.S3ArtifactFiles` |
| Web search and fetch | `web_search` | `core.web.WebSearch` | `tinyfish.TinyFish` |
| Sign-in | `authenticator` | `core.identity.Authenticator` | `clerk.ClerkAuthenticator` |

- **Speech to text:** the pipeline's timing (`StreamTiming`, `DetectionTiming`) was tuned on Sarvam, such as pieces of at most about 18 s. Measure it again.
- **Retrieval:** documents already indexed stay with the old service; each Material has to be ingested again.
- **Tracing** (Langfuse) is `app/llm/tracing.py`, off when its keys are empty.
- **Database:** any Postgres, through `DATABASE_URL`.
