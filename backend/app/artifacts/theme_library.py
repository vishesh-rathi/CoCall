"""The Deck Themes someone may lay a Deck out in (ADR 0022): CoCall's Presets, and the Themes
they uploaded, kept for them alone in Postgres.

An uploaded Theme is read in the Materials sandbox (`themes.read_theme`) before anything is
kept. Each person may keep `ThemeLimits.most_kept` and upload `ThemeLimits.uploads_per_hour`.
Removing one takes it off their list; Decks already laid out in it keep it, for their
Revisions.
"""

import dataclasses
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import DateTime, LargeBinary, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.artifacts.model import DEFAULT_THEME, DeckTheme, PresetTheme, ThemeId, UploadedTheme
from app.artifacts.themes import (
    PRESETS,
    DeckTemplate,
    Look,
    ReadTheme,
    preset,
    preset_look,
    preset_template,
    read_theme,
    unique_name,
)
from app.core.db import Base, SessionFactory
from app.core.locks import KeyedLocks
from app.core.rate_limit import RateLimitedError, RateLimiter

_HOUR_S = 3_600.0


@dataclass(frozen=True, slots=True)
class ThemeLimits:
    most_kept: int = 30
    """Uploaded Themes one person may keep at once."""
    uploads_per_hour: int = 20
    """Each is read in the sandbox: a bound on what one person can make the server do."""


@dataclass(frozen=True, slots=True)
class ThemeOption:
    """A Theme as the Panel lists it."""

    key: str
    """A Preset's key, or an uploaded Theme's id."""
    name: str
    look: Look
    uploaded: bool
    blurb: str = ""
    credit: str = ""
    """Whose palette a Preset's is."""
    thumbnail: bytes | None = None
    """An uploaded Theme's picture of its first slide, a small JPEG, if it came with one."""


class ThemeNotFoundError(LookupError):
    """No such Preset, nor uploaded Theme of this person's."""


class ThemeLibraryFullError(RuntimeError):
    """The person keeps `ThemeLimits.most_kept` Themes already."""


class TooManyThemeUploadsError(RateLimitedError):
    """The person uploaded `ThemeLimits.uploads_per_hour` Themes within the hour."""


class _ThemeRow(Base):
    __tablename__ = "deck_themes"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID]
    name: Mapped[str]
    filename: Mapped[str]
    template: Mapped[bytes] = mapped_column(LargeBinary)
    look: Mapped[dict[str, Any]] = mapped_column(JSONB)
    thumbnail: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# What a list reads: never the templates themselves, which may run to megabytes.
_LISTED = (_ThemeRow.id, _ThemeRow.name, _ThemeRow.look, _ThemeRow.thumbnail)


class ThemeRepository:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def add(self, owner_id: UUID, theme: ReadTheme) -> ThemeOption:
        row = _ThemeRow(
            id=uuid4(),
            owner_id=owner_id,
            name=theme.name,
            filename=theme.filename,
            template=theme.content,
            look=_LOOK.dump_python(theme.look, mode="json"),
            thumbnail=theme.thumbnail,
        )
        async with self._session_factory.begin() as session:
            session.add(row)
        return _option(row.id, row.name, row.look, row.thumbnail)

    async def of_owner(self, owner_id: UUID) -> list[ThemeOption]:
        """Their Themes not removed, newest first."""
        query = (
            select(*_LISTED)
            .where(_ThemeRow.owner_id == owner_id, _ThemeRow.removed_at.is_(None))
            .order_by(_ThemeRow.created_at.desc())
        )
        async with self._session_factory() as session:
            rows = (await session.execute(query)).all()
        return [
            _option(theme_id, name, look, thumbnail) for theme_id, name, look, thumbnail in rows
        ]

    async def find(self, owner_id: UUID, theme_id: ThemeId) -> ThemeOption | None:
        """Theirs, if not removed."""
        return next((t for t in await self.of_owner(owner_id) if t.key == str(theme_id)), None)

    async def template(self, theme_id: ThemeId) -> DeckTemplate | None:
        """Whoever's it is, removed or not: a Deck laid out in it is revised in it."""
        query = select(_ThemeRow.name, _ThemeRow.template).where(_ThemeRow.id == theme_id)
        async with self._session_factory() as session:
            found = (await session.execute(query)).one_or_none()
        if found is None:
            return None
        name, content = found
        return DeckTemplate(name=name, content=content, own_covers=True)

    async def remove(self, owner_id: UUID, theme_id: ThemeId) -> bool:
        """Off their list. False if it wasn't on it."""
        query = (
            update(_ThemeRow)
            .where(
                _ThemeRow.id == theme_id,
                _ThemeRow.owner_id == owner_id,
                _ThemeRow.removed_at.is_(None),
            )
            .values(removed_at=datetime.now(UTC))
            .returning(_ThemeRow.id)
        )
        async with self._session_factory.begin() as session:
            return (await session.execute(query)).scalar_one_or_none() is not None


_LOOK = TypeAdapter(Look)


def _option(
    theme_id: UUID, name: str, look: dict[str, Any], thumbnail: bytes | None
) -> ThemeOption:
    return ThemeOption(
        key=str(theme_id),
        name=name,
        look=_LOOK.validate_python(look),
        uploaded=True,
        thumbnail=thumbnail,
    )


class DeckThemes:
    def __init__(self, repository: ThemeRepository, limits: ThemeLimits | None = None) -> None:
        self._repository = repository
        self._limits = limits or ThemeLimits()
        self._uploads = RateLimiter(self._limits.uploads_per_hour, _HOUR_S)
        self._uploading = KeyedLocks[UUID]()

    @staticmethod
    def presets() -> list[ThemeOption]:
        """Every Preset, the default first."""
        return [
            ThemeOption(
                key=p.key,
                name=p.name,
                look=preset_look(p.key),
                uploaded=False,
                blurb=p.blurb,
                credit=p.credit,
            )
            for p in PRESETS
        ]

    async def uploaded(self, owner_id: UUID) -> list[ThemeOption]:
        """Theirs, newest first."""
        return await self._repository.of_owner(owner_id)

    @staticmethod
    def name_of(theme: DeckTheme) -> str:
        match theme:
            case PresetTheme(key=key):
                found = preset(key)
                return found.name if found else key
            case UploadedTheme(name=name):
                return name

    async def upload(self, owner_id: UUID, filename: str, content: bytes) -> ThemeOption:
        """Read and keep the Theme in the file. Raises ThemeLibraryFullError,
        TooManyThemeUploadsError, or UnreadableThemeError, worded for the uploader."""
        # One at a time for each person, so uploads at once can't pass the limit together.
        async with self._uploading.for_key(owner_id):
            kept = await self._repository.of_owner(owner_id)
            if len(kept) >= self._limits.most_kept:
                raise ThemeLibraryFullError
            if not self._uploads.try_acquire(owner_id):
                raise TooManyThemeUploadsError(
                    "Too many theme uploads", self._uploads.retry_after(owner_id)
                )
            theme = await read_theme(filename, content)
            named = dataclasses.replace(theme, name=unique_name(theme.name, [t.name for t in kept]))
            return await self._repository.add(owner_id, named)

    async def remove(self, owner_id: UUID, theme_id: ThemeId) -> None:
        if not await self._repository.remove(owner_id, theme_id):
            raise ThemeNotFoundError

    async def choose(self, owner_id: UUID, key: str | None) -> DeckTheme:
        """The Theme a Deck is requested in: a Preset by its key, one of the requester's own by
        its id, the default with none. Raises ThemeNotFoundError for any other."""
        if key is None:
            return PresetTheme(DEFAULT_THEME)
        if preset(key) is not None:
            return PresetTheme(key)
        try:
            theme_id = UUID(key)
        except ValueError:
            raise ThemeNotFoundError from None
        found = await self._repository.find(owner_id, theme_id)
        if found is None:
            raise ThemeNotFoundError
        return UploadedTheme(id=theme_id, name=found.name)

    async def template(self, theme: DeckTheme | None) -> DeckTemplate:
        """What a Deck in `theme` is drawn on: the default Preset for a Theme that's gone."""
        match theme:
            case PresetTheme(key=key) if preset(key) is not None:
                return preset_template(key)
            case UploadedTheme(id=theme_id):
                found = await self._repository.template(theme_id)
                return found or preset_template(DEFAULT_THEME)
            case _:
                return preset_template(DEFAULT_THEME)
