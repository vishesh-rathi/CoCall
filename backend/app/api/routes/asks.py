"""The Ask conversation: private questions from the Owner or a Delegate, answered only in the
Panel. Each person has their own conversation per meeting, which they can clear."""

import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, StringConstraints

from app.answers import AskRateLimitedError, AskTurn, ConversationClearedError
from app.api.deps import CurrentUser, ServicesDep, VisibleMeeting
from app.api.errors import too_many, wait_for
from app.llm import ModelError

log = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 2000

Question = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_CHARS)
]


class AskRequest(BaseModel):
    question: Question


class CitationView(BaseModel):
    material_id: UUID
    filename: str
    location: str
    """"page 3", "slide 3", "sheet Q3", or empty for a file indexed whole."""
    passage: str


class WebSourceView(BaseModel):
    title: str
    url: str
    site: str
    """The site's name or domain, such as "rbi.org.in"."""
    published: str | None


class AskView(BaseModel):
    id: int
    question: str
    answer: str
    found: bool
    from_transcript: bool | None
    """Whether the answer rests on what was said; null for answers from before it was kept."""
    materials: list[str] | None
    """The Materials the answer rests on; null for answers from before it was kept."""
    citations: list[CitationView] | None
    """The passages the answer rests on; null for answers from before they were cited."""
    web_sources: list[WebSourceView] | None = None
    """The web pages the answer rests on, when it looked something up; null for answers from
    before CoCall used the web."""
    asked_at: datetime

    @classmethod
    def of(cls, turn: AskTurn) -> "AskView":
        return cls(
            id=turn.id,
            question=turn.question,
            answer=turn.answer,
            found=turn.found,
            from_transcript=turn.from_transcript,
            materials=None if turn.materials is None else list(turn.materials),
            citations=None
            if turn.citations is None
            else [
                CitationView(
                    material_id=c.material_id,
                    filename=c.filename,
                    location=c.location,
                    passage=c.text,
                )
                for c in turn.citations
            ],
            web_sources=None
            if turn.web_sources is None
            else [
                WebSourceView(
                    title=w.title, url=w.url, site=w.domain or w.site, published=w.published
                )
                for w in turn.web_sources
            ],
            asked_at=turn.asked_at,
        )


class ConversationView(BaseModel):
    asks: list[AskView]


router = APIRouter(prefix="/meetings")


@router.get("/{meeting_id}/asks")
async def conversation(
    meeting: VisibleMeeting, user: CurrentUser, services: ServicesDep
) -> ConversationView:
    """The signed-in person's own conversation in the meeting, oldest first."""
    turns = await services.asks.conversation(meeting.id, user.id)
    return ConversationView(asks=[AskView.of(turn) for turn in turns])


@router.post("/{meeting_id}/asks")
async def ask(
    meeting: VisibleMeeting, body: AskRequest, user: CurrentUser, services: ServicesDep
) -> AskView:
    try:
        turn = await services.asks.ask(
            meeting.id, user.id, body.question, asked_by=user.name or user.email
        )
    except ConversationClearedError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This conversation was cleared. Ask again to start a new one."
        ) from error
    except AskRateLimitedError as error:
        raise too_many(
            error,
            "You're asking faster than CoCall can answer. "
            f"Please try again {wait_for(error.retry_after_s)}.",
        ) from error
    except ModelError as error:
        log.warning("Couldn't answer an Ask for meeting %s: %s", meeting.id, error)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "CoCall couldn't answer just now. Please try again."
        ) from error
    return AskView.of(turn)


@router.delete("/{meeting_id}/asks", status_code=status.HTTP_204_NO_CONTENT)
async def clear(meeting: VisibleMeeting, user: CurrentUser, services: ServicesDep) -> Response:
    """Clear the signed-in person's conversation; nobody else's is touched."""
    await services.asks.clear(meeting.id, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
