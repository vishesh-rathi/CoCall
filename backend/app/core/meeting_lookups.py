"""What a service may ask about a meeting's settings without depending on `meetings`: narrow
lookups the composition root fills from `MeetingRepository`, and tests from a lambda.

- `MeetingFlag`: a yes/no setting, such as voice on, or web checks on.
- `PrivateNames`: the names (codenames, clients) the Owner set that no web query may carry.
- `MeetingName`: how the meeting is named in what CoCall writes ("Acme Logistics").
- `OwnerName`: the Owner's name as the meeting may read it; None if they have none.
- `OwnersSide`: the participant keys marked as speaking for the Owner (the Owner's Side).
- `WebShare`: takes one web lookup from the meeting's share of the day's allowance; False once
  it is spent, so one meeting can't use up the web search every meeting relies on.
"""

from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID

type MeetingFlag = Callable[[UUID], Awaitable[bool]]
type PrivateNames = Callable[[UUID], Awaitable[Sequence[str]]]
type MeetingName = Callable[[UUID], Awaitable[str]]
type WebShare = Callable[[UUID], bool]
type OwnerName = Callable[[UUID], Awaitable[str | None]]
type OwnersSide = Callable[[UUID], Awaitable[frozenset[str]]]
