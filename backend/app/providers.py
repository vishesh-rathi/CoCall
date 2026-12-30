"""Which vendor does each job: the one module that names them (ADR 0025).

Every other module asks for a capability by its own protocol, so replacing a vendor is a package
that satisfies the protocol (`app/<vendor>/`) and its line here. Language models are chosen by
`LLM_PROVIDER` in `app.llm.providers`. `docs/agents/providers.md` walks through both.
"""

from contextlib import AbstractAsyncContextManager

import httpx

from app.artifacts import ArtifactFiles
from app.aws import BedrockKnowledgeBase, S3ArtifactFiles
from app.bridge import BridgeMessages
from app.clerk import ClerkAuthenticator
from app.core.config import Settings
from app.core.identity import Authenticator
from app.core.web import WebSearch
from app.llm import required_llm_keys
from app.materials import KnowledgeBase
from app.meetings import MeetingBridge
from app.recall import RecallClient, RecallMessages, RecallTranscription
from app.sarvam.language_id import SarvamLanguageId
from app.sarvam.stt import SarvamPool
from app.sarvam.transliteration import SarvamTransliterator
from app.sarvam.tts import TtsPool
from app.speech import LanguageOf, Recognition
from app.tinyfish import TinyFish
from app.transcript.code_mixing import Transliterator
from app.voice import Synthesis


def meeting_bridge(settings: Settings) -> AbstractAsyncContextManager[MeetingBridge]:
    return RecallClient.from_settings(settings, _bridge_transcription(settings))


def bridge_messages(settings: Settings) -> BridgeMessages:
    return RecallMessages(_bridge_transcription(settings))


def _bridge_transcription(settings: Settings) -> RecallTranscription | None:
    """The one switch (ADR 0005): it configures the bot and how its stream is read; None is our
    own pipeline."""
    return RecallTranscription() if settings.transcription_source == "recall" else None


def recognition(settings: Settings) -> Recognition:
    return SarvamPool.from_settings(settings)


def language_of(http: httpx.AsyncClient, settings: Settings) -> LanguageOf:
    return SarvamLanguageId.from_settings(http, settings).language_of


def transliterator(http: httpx.AsyncClient, settings: Settings) -> Transliterator:
    return SarvamTransliterator.from_settings(http, settings)


def synthesis(settings: Settings) -> Synthesis:
    return TtsPool.from_settings(settings)


def knowledge_base(settings: Settings) -> KnowledgeBase:
    return BedrockKnowledgeBase.from_settings(settings)


def artifact_files(settings: Settings) -> ArtifactFiles:
    return S3ArtifactFiles.from_settings(settings)


def web_search(http: httpx.AsyncClient, settings: Settings) -> WebSearch:
    return TinyFish.from_settings(http, settings)


def authenticator(http: httpx.AsyncClient, settings: Settings) -> Authenticator:
    return ClerkAuthenticator.from_settings(http, settings)


def required_settings(settings: Settings) -> dict[str, str]:
    """What the vendors above can't work without, by environment variable: outside development
    the app starts only with all of it."""
    return {
        "RECALL_API_KEY": settings.recall_api_key.get_secret_value(),
        **required_llm_keys(settings),
        "CLERK_SECRET_KEY": settings.clerk_secret_key.get_secret_value(),
        # Code-mixed text comes from Sarvam whichever source transcribes.
        "SARVAM_API_KEY": settings.sarvam_api_key.get_secret_value(),
        "AWS_ACCESS_KEY_ID": settings.aws_access_key_id,
        "AWS_SECRET_ACCESS_KEY": settings.aws_secret_access_key.get_secret_value(),
        "MATERIALS_BUCKET": settings.materials_bucket,
        "KNOWLEDGE_BASE_ID": settings.knowledge_base_id,
        "KNOWLEDGE_BASE_DATA_SOURCE_ID": settings.knowledge_base_data_source_id,
        "TINYFISH_API_KEY": settings.tinyfish_api_key.get_secret_value(),
    }
