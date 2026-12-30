"""Every migration can be undone, and together they make the tables the code expects.

The other tests only ever upgrade, so a downgrade that names a constraint wrongly would go
unnoticed until someone needed to roll back.
"""

import asyncio
import re
from importlib import import_module
from typing import Any
from uuid import uuid4

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.types import TypeEngine

from app.core.db import Base, create_engine
from tests.conftest import BACKEND_DIR


def test_every_migration_downgrades_and_upgrades_again(database_url: str) -> None:
    url = asyncio.run(_fresh_database(database_url))
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["configure_logger"] = False

    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")


async def test_the_migrations_make_the_columns_the_rows_declare(database_url: str) -> None:
    import_module("app.main")  # Loads every module that declares a table.
    engine = create_engine(database_url)
    async with engine.connect() as connection:
        differences = await connection.run_sync(_column_differences)
    await engine.dispose()

    assert differences == []


def _column_differences(connection: Connection) -> list[tuple[Any, ...]]:
    """Tables and columns only: indexes and constraints are named in the migrations alone."""
    context = MigrationContext.configure(connection, opts={"compare_type": _is_another_type})
    entries: list[Any] = compare_metadata(context, Base.metadata)
    changes: list[tuple[Any, ...]] = []
    for entry in entries:
        # What changes within one column comes as a list, everything else as a tuple.
        changes += entry if isinstance(entry, list) else [entry]
    return [
        change
        for change in changes
        if change[0].endswith(("_table", "_column", "_type", "_nullable"))
    ]


def _is_another_type(
    _context: object,
    _inspected: object,
    _column: object,
    stored: TypeEngine[Any],
    declared: TypeEngine[Any],
) -> bool:
    return _in_postgres(stored) != _in_postgres(declared)


def _in_postgres(kind: TypeEngine[Any]) -> str:
    """The type as Postgres names it, which keeps TEXT and an unbounded VARCHAR alike."""
    return re.sub(r"VARCHAR(?!\()", "TEXT", kind.compile(dialect=postgresql.dialect()))


async def _fresh_database(database_url: str) -> str:
    """An empty database beside the session's, so nothing the other tests rely on is touched."""
    name = f"roundtrip_{uuid4().hex[:8]}"
    engine = create_engine(database_url)
    async with engine.connect() as connection:
        await connection.execution_options(isolation_level="AUTOCOMMIT")
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()
    return make_url(database_url).set(database=name).render_as_string(hide_password=False)
