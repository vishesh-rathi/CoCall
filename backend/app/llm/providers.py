"""Which service answers model requests, and how it differs from the rest (ADR 0025).

Every provider is reached through one client (`openai_compatible`), as they all speak OpenAI's
chat completions. What differs is a row here: the address, the key, how it is asked to reason and
what else each request carries. A new provider is a key in `Settings`, its name in
`LlmProviderName` and a row in `_provider`; one that needs nothing special is `custom`, with no
code at all.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from pydantic import SecretStr

from app.core.config import ReasoningEffort, Settings

log = logging.getLogger(__name__)

type Body = Mapping[str, object]


class LlmConfigurationError(RuntimeError):
    """The chosen provider can't be used with the settings given."""


def _reasoning_effort(effort: ReasoningEffort) -> Body:
    """OpenAI's own parameter, which most compatible services take."""
    return {"reasoning_effort": effort}


def _openrouter_reasoning(effort: ReasoningEffort) -> Body:
    return {"reasoning": {"effort": effort}}


def _nothing() -> Body:
    return {}


@dataclass(frozen=True, slots=True)
class LlmProvider:
    label: str
    """Its name in logs and errors."""
    base_url: str
    key_name: str
    """The environment variable its key comes from."""
    key: SecretStr
    reasoning: Callable[[ReasoningEffort], Body] = _reasoning_effort
    """The part of a request that says how hard to reason."""
    body: Body = field(default_factory=_nothing)
    """What every request carries besides OpenAI's own parameters."""
    stream_body: Body = field(default_factory=_nothing)
    """What a streamed request carries on top."""
    forbids_retention: bool = False
    """Every request demands that what it carries is neither kept nor trained on (ADR 0017).
    For any other provider that rests on your agreement with them."""


# Route only to providers that honour every parameter, so the JSON schema is enforced.
# Transcripts and Internal Materials go only to providers that neither store nor train on them,
# and only to their Zero Data Retention endpoints, which keep no prompt or answer at all.
# Usage accounting: what each request cost, for its trace (ADR 0023).
_OPENROUTER_BODY: Body = {
    "provider": {"require_parameters": True, "data_collection": "deny", "zdr": True},
    "usage": {"include": True},
}

_MODEL_SETTINGS = (
    "llm_model",
    "llm_effort",
    "llm_fast_model",
    "answer_llm_model",
    "answer_llm_effort",
    "artifact_llm_model",
)
"""Their defaults are OpenRouter's model ids, and efforts chosen for those models."""


def llm_provider(settings: Settings) -> LlmProvider:
    """The provider `LLM_PROVIDER` names. Raises LlmConfigurationError if a model setting still
    has its default, which only OpenRouter would know, or a custom provider has no address."""
    provider = _provider(settings)
    if settings.llm_provider == "openrouter":
        return provider
    unset = [name.upper() for name in _MODEL_SETTINGS if name not in settings.model_fields_set]
    if settings.llm_provider == "custom" and not settings.llm_base_url:
        unset.insert(0, "LLM_BASE_URL")
    if unset:
        raise LlmConfigurationError(
            f"Set {', '.join(unset)} for LLM_PROVIDER={settings.llm_provider}: "
            "the defaults are OpenRouter's"
        )
    return provider


def warn_of_retention(provider: LlmProvider) -> None:
    if not provider.forbids_retention:
        log.warning(
            "%s is not told, request by request, to keep nothing and train on nothing. Send real "
            "meetings only on a plan whose terms promise it (ADR 0017); free tiers rarely do",
            provider.label,
        )


def decisions_from_openrouter(settings: Settings) -> bool:
    """Whether the decision gates run on OpenRouter's decision models, or on `LLM_FAST_MODEL`."""
    if settings.decision_provider == "auto":
        return settings.llm_provider == "openrouter"
    return settings.decision_provider == "openrouter"


def required_llm_keys(settings: Settings) -> dict[str, str]:
    """Every key the chosen providers need, by environment variable."""
    provider = llm_provider(settings)
    keys = {provider.key_name: provider.key.get_secret_value()}
    if decisions_from_openrouter(settings):
        keys["OPENROUTER_API_KEY"] = settings.openrouter_api_key.get_secret_value()
    return keys


def _provider(settings: Settings) -> LlmProvider:
    match settings.llm_provider:
        case "openrouter":
            return LlmProvider(
                label="OpenRouter",
                base_url="https://openrouter.ai/api/v1",
                key_name="OPENROUTER_API_KEY",
                key=settings.openrouter_api_key,
                reasoning=_openrouter_reasoning,
                body=_OPENROUTER_BODY,
                forbids_retention=True,
            )
        case "gemini":
            return LlmProvider(
                label="Gemini",
                base_url="https://generativelanguage.googleapis.com/v1beta/openai",
                key_name="GEMINI_API_KEY",
                key=settings.gemini_api_key,
                stream_body={"stream_options": {"include_usage": True}},
            )
        case "nvidia":
            return LlmProvider(
                label="NVIDIA NIM",
                base_url="https://integrate.api.nvidia.com/v1",
                key_name="NVIDIA_API_KEY",
                key=settings.nvidia_api_key,
            )
        case "meshapi":
            return LlmProvider(
                label="Mesh API",
                base_url="https://api.meshapi.ai/v1",
                key_name="MESHAPI_API_KEY",
                key=settings.meshapi_api_key,
            )
        case "custom":
            return LlmProvider(
                label="The language model provider",
                base_url=settings.llm_base_url,
                key_name="LLM_API_KEY",
                key=settings.llm_api_key,
            )
