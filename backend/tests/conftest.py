from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.community.postgres import PostgresContainer

from cocall.accounts import UserRepository
from cocall.db import SessionFactory, create_engine, create_session_factory
from cocall.meetings import Meeting, MeetingRepository, Platform

BACKEND_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A throwaway Postgres with all Alembic migrations applied."""
    with PostgresContainer("postgres:17-alpine", driver="asyncpg") as postgres:
        url = postgres.get_connection_url()
        _upgrade_to_head(url)
        yield url


def _upgrade_to_head(url: str) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(database_url)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def session_factory(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


async def create_meeting(
    session_factory: SessionFactory,
    *,
    platform: Platform = Platform.GOOGLE_MEET,
    url: str = "https://meet.google.com/abc-defg-hij",
) -> Meeting:
    """A meeting owned by a fresh user, stored directly through the repositories."""
    owner = await UserRepository(session_factory).sign_in(
        email=f"{uuid4().hex[:12]}@example.com", name="Asha"
    )
    return await MeetingRepository(session_factory).create(
        owner_id=owner.id, platform=platform, url=url, ingest_token=uuid4().hex
    )
