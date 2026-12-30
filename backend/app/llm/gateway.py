"""The one way to a model (ADR 0024): every model CoCall uses, handed out by its role, already
wrapped as it must be: the shared guardrails (ADR 0016), then redaction under the privacy
policy (ADR 0017), restoring what the model writes for the audience the role writes for.

The composition root builds one `Gateway` and asks it for models; nothing else builds a
model adapter, so no use of a model can skip a wrapper or restore for the wrong audience.
"""

from collections.abc import Mapping
from enum import StrEnum
from functools import cache

import httpx
from langfuse import Langfuse

from app.core.config import ReasoningEffort, Settings
from app.llm.decisions import DecisionModel, PromptedDecisions
from app.llm.guardrails import GuardedModel, GuardedStreaming
from app.llm.model import Model, StreamingModel
from app.llm.openai_compatible import TIMEOUT_S, OpenAICompatibleModel
from app.llm.openrouter_decisions import OpenRouterDecisions
from app.llm.providers import decisions_from_openrouter, llm_provider, warn_of_retention
from app.llm.redaction import RedactingDecisions, RedactingModel, RedactingStreaming
from app.privacy import POLICY, Audience, Policy


class Role(StrEnum):
    """What a model is used for, which fixes the model and who reads what it writes."""

    ANSWER_MEETING = "answer_meeting"
    """Answers for everyone in the call, in meeting chat."""
    ANSWER_PANEL = "answer_panel"
    """Answers for the Owner and Delegates, in the Panel."""
    CAREFUL = "careful"
    """Verdicts, Corrections and exports for the Owner and Delegates: accuracy before speed."""
    FAST = "fast"
    """Small jobs whose output the Owner's side reads, or that a filter checks before it goes
    anywhere: search queries, keyterms, the Verifier's first look."""
    ARTIFACT = "artifact"
    """Artifacts, drafted for the Owner and Delegates."""
    VOICE = "voice"
    """Spoken answers, heard by everyone in the call."""
    CLAIM_GATE = "claim_gate"
    WEB_GATE = "web_gate"
    SUBJECT_GATE = "subject_gate"
    MODERATION = "moderation"
    INJECTION_SCREEN = "injection_screen"
    ADDRESS_GATE = "address_gate"
    """Whether someone who said the Agent's name was speaking to it."""


_AUDIENCES = {
    Role.ANSWER_MEETING: Audience.MEETING,
    Role.ANSWER_PANEL: Audience.PANEL,
    Role.CAREFUL: Audience.PANEL,
    Role.FAST: Audience.PANEL,
    Role.ARTIFACT: Audience.PANEL,
    Role.VOICE: Audience.MEETING,
}
_ARTIFACT_TIMEOUT_S = 590.0
"""An Artifact is long writing: a deck or a sheet takes minutes."""
_DECISION_TIMEOUT_S = 10.0
"""A decision asked of a language model, which someone may be waiting on."""


class Gateway:
    """Models by role. Fakes stand in for the provider by role (tests, local runs); they are
    wrapped like the real ones."""

    def __init__(
        self,
        settings: Settings,
        langfuse: Langfuse | None,
        policy: Policy = POLICY,
        *,
        fake_models: Mapping[Role, Model] | None = None,
        fake_streaming: Mapping[Role, StreamingModel] | None = None,
        fake_decisions: Mapping[Role, DecisionModel] | None = None,
    ) -> None:
        """Raises LlmConfigurationError if the chosen provider can't be used as configured."""
        warn_of_retention(llm_provider(settings))
        self._settings = settings
        self._langfuse = langfuse
        self._policy = policy
        self._models = {
            Role.ANSWER_MEETING: settings.answer_llm_model,
            Role.ANSWER_PANEL: settings.answer_llm_model,
            Role.CAREFUL: settings.llm_model,
            Role.FAST: settings.llm_fast_model,
            Role.ARTIFACT: settings.artifact_llm_model,
            Role.VOICE: settings.voice_llm_model or settings.answer_llm_model,
        }
        # A role not listed reasons at its model's default effort.
        self._efforts = {
            Role.ANSWER_MEETING: settings.answer_llm_effort,
            Role.ANSWER_PANEL: settings.answer_llm_effort,
            Role.VOICE: settings.answer_llm_effort,
            Role.CAREFUL: settings.llm_effort,
        }
        self._decision_models = {
            Role.CLAIM_GATE: settings.claim_decision_model,
            Role.WEB_GATE: settings.web_decision_model,
            Role.SUBJECT_GATE: settings.subject_decision_model,
            Role.MODERATION: settings.moderation_decision_model,
            Role.INJECTION_SCREEN: settings.injection_decision_model,
            Role.ADDRESS_GATE: settings.address_decision_model,
        }
        self._fake_models = dict(fake_models or {})
        self._fake_streaming = dict(fake_streaming or {})
        self._fake_decisions = dict(fake_decisions or {})

    def model(self, role: Role) -> Model:
        model = self._fake_models.get(role) or self._language_model(role)
        return GuardedModel(RedactingModel(model, _AUDIENCES[role], self._policy))

    def streaming(self, role: Role) -> StreamingModel:
        model = self._fake_streaming.get(role) or self._language_model(role)
        return GuardedStreaming(RedactingStreaming(model, _AUDIENCES[role], self._policy))

    def decisions(self, role: Role, http: httpx.AsyncClient) -> DecisionModel:
        """Decision models answer with probabilities, never text, so only redaction applies."""
        decisions = self._fake_decisions.get(role) or self._decision_model(role, http)
        return RedactingDecisions(decisions, self._policy)

    def _decision_model(self, role: Role, http: httpx.AsyncClient) -> DecisionModel:
        if decisions_from_openrouter(self._settings):
            return OpenRouterDecisions.from_settings(
                http, self._settings, self._decision_models[role], self._langfuse
            )
        return PromptedDecisions(self._client(self._models[Role.FAST], _DECISION_TIMEOUT_S, None))

    def _language_model(self, role: Role) -> OpenAICompatibleModel:
        timeout_s = _ARTIFACT_TIMEOUT_S if role is Role.ARTIFACT else TIMEOUT_S
        return self._client(self._models[role], timeout_s, self._efforts.get(role))

    @cache  # noqa: B019 -- one Gateway per process; each model's client is built once and shared
    def _client(
        self, model_id: str, timeout_s: float, effort: ReasoningEffort | None
    ) -> OpenAICompatibleModel:
        return OpenAICompatibleModel.from_settings(
            self._settings,
            model_id=model_id,
            timeout_s=timeout_s,
            langfuse=self._langfuse,
            effort=effort,
        )
