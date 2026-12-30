"""Who a request comes from, whichever service signed them in; `clerk` is the one that does."""

from dataclasses import dataclass
from typing import Protocol

from starlette.requests import HTTPConnection


@dataclass(frozen=True, slots=True)
class Identity:
    """Someone signed in, with an email address the sign-in service has verified."""

    user_id: str
    """The service's own id for them: the one thing that never changes, as an email may."""
    email: str
    name: str
    """Empty if they gave none: their email never stands in, as the other company reads the
    Owner's name in the call."""


class IdentityUnavailableError(Exception):
    """The sign-in service couldn't be reached or answered with an error: who is asking can't be
    told, which isn't the same as their being signed out."""


class Authenticator(Protocol):
    """Who signed in, from the session token a request or websocket carries (ADR 0009)."""

    async def identify(self, connection: HTTPConnection) -> Identity | None:
        """None if signed out; raises IdentityUnavailableError if that can't be told now."""
        ...

    async def still_exists(self, user_id: str) -> bool:
        """Whether the service has this user; raises IdentityUnavailableError if that can't be
        told now."""
        ...
