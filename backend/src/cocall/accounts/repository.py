import uuid

from sqlalchemy import String
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, mapped_column

from cocall.accounts.model import User, UserId
from cocall.db import Base, SessionFactory


class _UserRow(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str]

    def to_user(self) -> User:
        return User(id=self.id, email=self.email, name=self.name)


class UserRepository:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def sign_in(self, *, email: str, name: str) -> User:
        """The account for a verified email, created on first sign-in; keeps the latest name."""
        statement = (
            insert(_UserRow)
            .values(id=uuid.uuid4(), email=normalize_email(email), name=name)
            .on_conflict_do_update(index_elements=[_UserRow.email], set_={"name": name})
            .returning(_UserRow)
        )
        async with self._session_factory() as session, session.begin():
            row = (await session.execute(statement)).scalar_one()
            return row.to_user()

    async def get(self, user_id: UserId) -> User | None:
        async with self._session_factory() as session:
            row = await session.get(_UserRow, user_id)
        return row.to_user() if row else None


def normalize_email(email: str) -> str:
    """Emails are compared case-insensitively, so Delegates match however they were typed."""
    return email.strip().lower()
