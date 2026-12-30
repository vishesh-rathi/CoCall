"""The model interfaces and their adapters: language models from any OpenAI-compatible provider
(ADR 0025) and decision models, the guardrails around every request (ADR 0016), and the redaction
of identifiers and credentials before any request leaves (ADR 0017). Models are
had only from the `Gateway`, by role, which applies both under the privacy policy (ADR 0024). Every
request is traced to Langfuse when it is configured (ADR 0023)."""

from langfuse import Langfuse

from app.llm.decisions import DecisionModel
from app.llm.gateway import Gateway, Role
from app.llm.guardrails import untrusted
from app.llm.model import Model, ModelError, StreamingModel
from app.llm.providers import LlmConfigurationError, required_llm_keys
from app.llm.screening import InjectionScreen, ScreenLimits
from app.llm.tracing import LangfuseTracer, langfuse_from_settings

__all__ = [
    "DecisionModel",
    "Gateway",
    "InjectionScreen",
    "Langfuse",
    "LangfuseTracer",
    "LlmConfigurationError",
    "Model",
    "ModelError",
    "Role",
    "ScreenLimits",
    "StreamingModel",
    "langfuse_from_settings",
    "required_llm_keys",
    "untrusted",
]
