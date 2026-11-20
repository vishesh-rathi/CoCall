from dataclasses import dataclass
from uuid import UUID

type UserId = UUID


@dataclass(frozen=True, slots=True)
class User:
    """A CoCall account: whoever signs in to the Companion Panel."""

    id: UserId
    email: str
    name: str
