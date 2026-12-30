import contextlib
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

import anyio
from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

type SessionFactory = async_sessionmaker[AsyncSession]

log = logging.getLogger(__name__)

_POOLED_CONNECTIONS = 10
STARTUP_CONNECT_ATTEMPTS = 5
STARTUP_CONNECT_WAIT_S = 2.0
"""Between attempts, doubling: about 30 s in all, longer than a Neon branch takes to wake."""

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base for the ORM rows each repository keeps to itself."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class MeetingGoneError(LookupError):
    """A row was written for a meeting that doesn't exist, typically deleted meanwhile."""

    def __init__(self, meeting_id: UUID) -> None:
        super().__init__(f"No meeting {meeting_id}; it was deleted, or never existed")


@asynccontextmanager
async def writing_for_meeting(
    session_factory: SessionFactory, meeting_id: UUID
) -> AsyncGenerator[AsyncSession]:
    """Keep the meeting out of the Trash until the write commits. Concurrent writers
    can share the row lock, but deleting or marking the meeting deleted must wait."""
    async with session_factory() as session, session.begin():
        active = await session.scalar(
            text("SELECT 1 FROM meetings WHERE id = :id AND deleted_at IS NULL FOR SHARE"),
            {"id": meeting_id},
        )
        if not active:
            raise MeetingGoneError(meeting_id)
        yield session


def create_engine(database_url: str) -> AsyncEngine:
    # Neon suspends an idle compute after 5 minutes and drops its connections; pre-ping swaps a dead
    # pooled connection for a fresh one (which wakes the compute) instead of failing the request.
    # An answer reads several things at once, so that many connections stay open between answers.
    return create_async_engine(database_url, pool_pre_ping=True, pool_size=_POOLED_CONNECTIONS)


_ONE_BACKEND_LOCK = 0x636F63616C6C  # "cocall"
"""The session advisory lock the running backend holds on its database."""


class AnotherBackendRunningError(RuntimeError):
    """A backend is already running on this database."""


@asynccontextmanager
async def the_only_backend(engine: AsyncEngine) -> AsyncGenerator[None]:
    """Hold the database's one-backend lock while the app runs; raise AnotherBackendRunningError
    if another process holds it.

    Live Transcripts, voice state, mutes in effect and rate limits live in this process's memory,
    so a second uvicorn worker or instance would split them: it refuses to start instead. Checked
    at startup; if Neon drops the idle connection later the lock goes with it, but the backend
    already running is unaffected. Needs a direct (not pooled) connection, as `DATABASE_URL` is.
    """
    async with _first_connection(engine) as connection:
        held = await connection.scalar(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": _ONE_BACKEND_LOCK}
        )
        await connection.commit()
        if not held:
            raise AnotherBackendRunningError(
                "Another CoCall backend is running on this database; run one worker only"
            )
        try:
            yield
        finally:
            with contextlib.suppress(Exception):
                await connection.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": _ONE_BACKEND_LOCK}
                )
                await connection.commit()


@asynccontextmanager
async def _first_connection(
    engine: AsyncEngine,
    *,
    attempts: int = STARTUP_CONNECT_ATTEMPTS,
    wait_s: float = STARTUP_CONNECT_WAIT_S,
) -> AsyncGenerator[AsyncConnection]:
    """The startup's first connection, tried again while the database can't be reached: a Neon
    branch waking from idle, or a DNS lookup that misses once, mustn't stop the backend (under
    `--reload` nothing would start it again until a file changed)."""
    attempt = 1
    while True:
        try:
            connection = await engine.connect()
        except OSError as error:  # Includes socket.gaierror and refused connections.
            if attempt >= attempts:
                raise
            log.warning("Couldn't reach the database (%s); trying again in %.0f s", error, wait_s)
            await anyio.sleep(wait_s)
            attempt, wait_s = attempt + 1, wait_s * 2
            continue
        try:
            yield connection
        finally:
            await connection.close()
        return


def create_session_factory(engine: AsyncEngine) -> SessionFactory:
    return async_sessionmaker(engine, expire_on_commit=False)
