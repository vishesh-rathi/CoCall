import socket
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.community.postgres import PostgresContainer

from app.core.config import Settings
from app.core.db import SessionFactory, create_engine, create_session_factory
from app.meetings import Meeting, MeetingRepository, Platform
from tests.fakes.accounts import signed_in

pytest_plugins = ["tests.fakes.tracing"]

BACKEND_DIR = Path(__file__).resolve().parent.parent
_LOCAL_HOSTS = {None, "localhost", "127.0.0.1", "::1", "0.0.0.0"}


@pytest.fixture(autouse=True)
def without_the_developers_env_file(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only live tests read .env, for its API keys; everything else is configured explicitly."""
    if request.node.get_closest_marker("live") is None:
        monkeypatch.setitem(Settings.model_config, "env_file", None)


@pytest.fixture(autouse=True)
def without_the_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only live tests reach real vendors: any other test looking up a host beyond this machine
    fails at once, rather than calling a vendor with a test key."""
    if request.node.get_closest_marker("live") is not None:
        return
    lookup = socket.getaddrinfo

    def local_only(host: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name not in _LOCAL_HOSTS:
            raise OSError(f"{name} is beyond this machine: fake it, or mark the test live")
        return lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", local_only)


TAG = "kk"


@pytest.fixture
def placeholder_tag(monkeypatch: pytest.MonkeyPatch) -> str:
    """Every request's placeholders carry `TAG`, for a canned reply that writes one back."""

    def choice(_alphabet: str) -> str:
        return TAG[0]

    monkeypatch.setattr("app.privacy.redaction.secrets.choice", choice)
    return TAG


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
    owner = await signed_in(session_factory, email=f"{uuid4().hex[:12]}@example.com", name="Asha")
    return await MeetingRepository(session_factory).create(
        owner_id=owner.id, platform=platform, url=url, ingest_token=uuid4().hex
    )
