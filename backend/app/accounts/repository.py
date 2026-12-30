import logging
import uuid
from collections.abc import Awaitable, Callable

import anyio
from sqlalchemy import String, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.accounts.model import User, UserId
from app.core.db import Base, SessionFactory

log = logging.getLogger(__name__)

type StillExists = Callable[[str], Awaitable[bool]]
"""Whether Clerk still has the user with this id; raises if it can't say now."""

type EmailChanged = Callable[[AsyncSession, str, str], Awaitable[None]]
"""Moves what is kept under someone's old email to their new one, in the same transaction."""


class _UserRow(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    clerk_user_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    """Who this is, whatever their email; None for an account from before it was kept, until
    they next sign in."""
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    """Their verified email when they last signed in; None once it became someone else's."""
    name: Mapped[str]

    def to_user(self) -> User:
        return User(id=self.id, email=self.email or "", name=self.name)


class UserRepository:
    def __init__(self, session_factory: SessionFactory, *, still_exists: StillExists) -> None:
        self._session_factory = session_factory
        self._still_exists = still_exists
        self._changing = anyio.Lock()
        """One account made or changed at a time: a page's first requests all come at once."""
        self._email_changed: list[EmailChanged] = []

    def when_email_changes(self, move: EmailChanged) -> None:
        self._email_changed.append(move)

    async def sign_in(self, *, clerk_user_id: str, email: str, name: str) -> User:
        """The account of this Clerk user, made on first sign-in; keeps the latest verified
        email and name, so a new email address changes nothing else.

        An account not yet known by its Clerk user is found by its email. So is one whose Clerk
        user is gone (deleted and signed up again, or CoCall moved to another Clerk instance).
        But an address that passed from one Clerk user to another brings no account with it.
        """
        email = normalize_email(email)
        # Every signed-in request comes through here.
        if user := await self._unchanged(clerk_user_id, email, name):
            return user
        async with self._changing:
            if user := await self._unchanged(clerk_user_id, email, name):
                return user
            return await self._changed(clerk_user_id, email, name)

    async def _unchanged(self, clerk_user_id: str, email: str, name: str) -> User | None:
        async with self._session_factory() as session:
            row = await _known(session, clerk_user_id)
        if row is None or (row.email, row.name) != (email, name):
            return None
        return row.to_user()

    async def _changed(self, clerk_user_id: str, email: str, name: str) -> User:
        async with self._session_factory() as session:
            known = await _known(session, clerk_user_id)
            holder = await session.scalar(select(_UserRow).where(_UserRow.email == email))
        # Asked with no transaction open: Clerk may take seconds to answer.
        if (
            known is None
            and holder is not None
            and (holder.clerk_user_id is None or not await self._still_exists(holder.clerk_user_id))
        ):
            known = holder
        async with self._session_factory() as session, session.begin():
            if holder is not None and (known is None or holder.id != known.id):
                log.info("Account %s no longer holds its email: it is now another's", holder.id)
                await session.execute(
                    update(_UserRow).where(_UserRow.id == holder.id).values(email=None)
                )
            row = await session.get(_UserRow, known.id) if known is not None else None
            if row is None:
                row = _UserRow(id=uuid.uuid4())
                session.add(row)
            if row.email is not None and row.email != email:
                for move in self._email_changed:
                    await move(session, row.email, email)
            row.clerk_user_id, row.email, row.name = clerk_user_id, email, name
            await session.flush()
            return row.to_user()

    async def get(self, user_id: UserId) -> User | None:
        async with self._session_factory() as session:
            row = await session.get(_UserRow, user_id)
        return row.to_user() if row else None


async def _known(session: AsyncSession, clerk_user_id: str) -> _UserRow | None:
    return await session.scalar(select(_UserRow).where(_UserRow.clerk_user_id == clerk_user_id))


def normalize_email(email: str) -> str:
    """Emails are compared case-insensitively, so Delegates match however they were typed."""
    return email.strip().lower()
