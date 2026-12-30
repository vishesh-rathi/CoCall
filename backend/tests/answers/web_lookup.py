"""Answers that may look a public fact up on the web, and the model's two passes at it."""

from typing import Any

from app.answers.engine import Answers
from app.answers.web import LookupLimits, WebLookup
from app.core.meeting_lookups import WebShare
from app.llm import StreamingModel
from app.transcript.model import MeetingId
from tests.answers.sources import Sources, rewriting_to
from tests.fakes.web import FakeWeb
from tests.llm.scripted_model import Request, ScriptedModel

LIMITS = LookupLimits(results=3, pages_fetched=1, page_chars=500, timeout_s=1.0)
LOOKS_UP = {"answer": "Let me look that up.", "web_query": "RBI repo rate December 2026"}
FROM_RBI = {
    "answer": "According to rbi.org.in, the repo rate is 5.25 per cent as of 05-Dec-2026.",
    "web_query": "",
    "web_results": ["W1", "W7"],
}


def two_passes(first: dict[str, Any], second: dict[str, Any]) -> ScriptedModel:
    """The model asks to search in its first answer and answers from the results in the next."""

    def script(request: Request) -> dict[str, Any]:
        base: dict[str, Any] = {
            "found": True,
            "from_transcript": False,
            "passages": [],
            "web_results": [],
        }
        return base | (second if "<web_results" in request.prompt else first)

    return ScriptedModel(script)


def with_web(
    sources: Sources,
    model: ScriptedModel,
    web: FakeWeb,
    *,
    allowed: bool = True,
    client: str | None = None,
    voice_model: StreamingModel | None = None,
    web_share: WebShare | None = None,
) -> Answers:
    """Answers that may search `web`, in a meeting with `client` named as the client."""

    async def web_allowed(_meeting_id: MeetingId) -> bool:
        return allowed

    async def private_names(_meeting_id: MeetingId) -> list[str]:
        return [client] if client else []

    return Answers(
        model,
        rewriting_to("unused"),
        sources.transcripts,
        sources.materials,
        voice_model=voice_model,
        web=WebLookup(web, LIMITS),
        web_allowed=web_allowed,
        private_names=private_names,
        web_share=web_share,
    )
