"""Error answers worded for the person using the app.

Every error response carries `{"detail": "<one plain sentence or two>"}`, which the frontend shows
as is: what went wrong and what to do, never a stack trace, field path or library message. What
actually failed is logged.
"""

import logging
import math

from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.rate_limit import RateLimitedError

log = logging.getLogger(__name__)

SIGN_IN = "Please sign in to continue."
CANT_CHECK_SIGN_IN = "CoCall can't check your sign-in just now. Please try again in a minute."
MEETING_NOT_FOUND = (
    "This meeting couldn't be found. It may have been deleted, or you may not have access to it."
)
MEETING_OVER = "This meeting is over, so there's nothing to mute."
SOMETHING_WENT_WRONG = "Something went wrong on our side. Please try again in a minute."
_INVALID = "Some of what was sent isn't valid. Please check it and try again."
_INVALID_FIELD: dict[tuple[str, ...], str] = {
    ("body", "email"): "That doesn't look like an email address. Please check it and try again.",
    ("body", "url"): (
        "That doesn't look like a meeting link. Copy it from your meeting invite and try again."
    ),
    ("body", "file"): "No file arrived. Please choose the file again and upload it.",
    ("body", "client_name"): (
        "That client name is too long. Please shorten it to 200 characters or fewer."
    ),
}
"""A plainer message for a field, by its exact place in the request: a field elsewhere that
happens to share a name (a nested `url`) gets the general message, never a wrong one."""


def too_large(max_bytes: int) -> str:
    return f"This file is too large. Files up to {max_bytes // (1024 * 1024)} MB can be uploaded."


def too_many(error: RateLimitedError, detail: str) -> HTTPException:
    """429 for someone past a limit, saying when they may try again."""
    retry_after = max(1, math.ceil(error.retry_after_s))
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS, detail, headers={"Retry-After": str(retry_after)}
    )


def wait_for(seconds: float) -> str:
    """ "in 3 minutes", "in about an hour": when someone past a limit may try again."""
    minutes = max(1, math.ceil(seconds / 60))
    if minutes >= 55:
        return "in about an hour"
    return "in a minute" if minutes == 1 else f"in {minutes} minutes"


async def invalid_request(_request: Request, error: Exception) -> JSONResponse:
    """FastAPI's validation errors list field paths and parser messages: say it plainly instead."""
    assert isinstance(error, RequestValidationError)
    # Where and what kind, never the input itself: it may hold anything the user typed.
    problems = [(e["loc"], e["type"]) for e in error.errors()]
    log.info("Refused an invalid request: %s", problems)
    places = {tuple(map(str, loc)) for loc, _ in problems}
    detail = next(
        (message for place, message in _INVALID_FIELD.items() if place in places), _INVALID
    )
    return JSONResponse({"detail": detail}, status.HTTP_422_UNPROCESSABLE_CONTENT)


async def meeting_not_found(_request: Request, _error: Exception) -> JSONResponse:
    """The access policy's refusal: a meeting the user may not see reads like a missing one."""
    return JSONResponse({"detail": MEETING_NOT_FOUND}, status.HTTP_404_NOT_FOUND)


async def owner_only(_request: Request, _error: Exception) -> JSONResponse:
    """The access policy's refusal of an Owner-only operation by a Delegate."""
    return JSONResponse(
        {"detail": "Only the meeting's Owner can do that."}, status.HTTP_403_FORBIDDEN
    )


async def unexpected(_request: Request, _error: Exception) -> JSONResponse:
    """Any error no route answered: the server still logs it in full."""
    return JSONResponse({"detail": SOMETHING_WENT_WRONG}, status.HTTP_500_INTERNAL_SERVER_ERROR)
