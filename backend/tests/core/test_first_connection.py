"""The startup's first connection is tried again while the database can't be reached, so a
Neon branch waking up or one missed DNS lookup doesn't stop the backend."""

import socket
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import _first_connection  # pyright: ignore[reportPrivateUsage]


class Connection:
    closed = False

    async def close(self) -> None:
        self.closed = True


class FlakyEngine:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.attempts = 0

    async def connect(self) -> Connection:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise socket.gaierror(8, "nodename nor servname provided, or not known")
        return Connection()


def engine(failures: int) -> tuple[FlakyEngine, AsyncEngine]:
    flaky = FlakyEngine(failures)
    return flaky, cast(AsyncEngine, cast(Any, flaky))


async def test_a_missed_lookup_is_tried_again(caplog: pytest.LogCaptureFixture) -> None:
    flaky, as_engine = engine(failures=2)

    async with _first_connection(as_engine, attempts=5, wait_s=0) as connection:
        assert not cast(Connection, connection).closed

    assert cast(Connection, connection).closed
    assert flaky.attempts == 3
    assert "Couldn't reach the database" in caplog.text


async def test_past_its_attempts_it_gives_up_with_the_error() -> None:
    flaky, as_engine = engine(failures=10)

    with pytest.raises(socket.gaierror):
        async with _first_connection(as_engine, attempts=3, wait_s=0):
            pass

    assert flaky.attempts == 3
