"""The Themes someone may lay a Deck out in: the Presets and their own uploads, kept for them
alone, within limits, and still there for a Deck's Revisions once removed (ADR 0022)."""

import asyncio
from uuid import UUID, uuid4

import pytest

from app.artifacts import (
    DeckThemes,
    PresetTheme,
    ThemeLibraryFullError,
    ThemeLimits,
    ThemeNotFoundError,
    ThemeRepository,
    TooManyThemeUploadsError,
    UploadedTheme,
)
from app.artifacts.themes import preset_template
from app.core.db import SessionFactory
from tests.artifacts.templates import template
from tests.fakes.accounts import signed_in

BRAND = template(colours={"accent1": "E4572E"})


async def person(session_factory: SessionFactory) -> UUID:
    user = await signed_in(session_factory, email=f"{uuid4().hex[:12]}@example.com", name="Asha")
    return user.id


def library(session_factory: SessionFactory, **limits: int) -> DeckThemes:
    return DeckThemes(ThemeRepository(session_factory), ThemeLimits(**limits))


async def test_an_uploaded_theme_is_listed_for_its_uploader_alone(
    session_factory: SessionFactory,
) -> None:
    themes = library(session_factory)
    asha, ravi = await person(session_factory), await person(session_factory)

    kept = await themes.upload(asha, "Acme brand.pptx", BRAND)

    [listed] = await themes.uploaded(asha)
    assert listed == kept
    assert (listed.name, listed.uploaded, listed.look.accent) == ("Acme brand", True, "#E4572E")
    assert listed.thumbnail is not None
    assert await themes.uploaded(ravi) == []
    with pytest.raises(ThemeNotFoundError):
        await themes.remove(ravi, UUID(kept.key))
    assert await themes.uploaded(asha) == [kept]


async def test_a_deck_is_requested_in_a_preset_or_its_requesters_own_theme(
    session_factory: SessionFactory,
) -> None:
    themes = library(session_factory)
    asha, ravi = await person(session_factory), await person(session_factory)
    kept = await themes.upload(asha, "Acme brand.pptx", BRAND)

    assert await themes.choose(asha, None) == PresetTheme("boardroom")
    assert await themes.choose(asha, "nord") == PresetTheme("nord")
    assert await themes.choose(asha, kept.key) == UploadedTheme(UUID(kept.key), "Acme brand")
    for refused in (kept.key, "no-such-preset", str(uuid4())):
        with pytest.raises(ThemeNotFoundError):
            await themes.choose(ravi, refused)


async def test_a_removed_theme_leaves_the_list_but_still_lays_out_its_decks(
    session_factory: SessionFactory,
) -> None:
    themes = library(session_factory)
    asha = await person(session_factory)
    kept = await themes.upload(asha, "Acme brand.pptx", BRAND)
    chosen = await themes.choose(asha, kept.key)

    await themes.remove(asha, UUID(kept.key))

    assert await themes.uploaded(asha) == []
    with pytest.raises(ThemeNotFoundError):
        await themes.choose(asha, kept.key)
    drawn_on = await themes.template(chosen)
    assert (drawn_on.name, drawn_on.own_covers) == ("Acme brand", True)
    with pytest.raises(ThemeNotFoundError):
        await themes.remove(asha, UUID(kept.key))


async def test_a_deck_without_a_theme_or_with_one_gone_is_laid_out_in_the_default(
    session_factory: SessionFactory,
) -> None:
    themes = library(session_factory)

    assert await themes.template(None) == preset_template("boardroom")
    assert await themes.template(UploadedTheme(uuid4(), "Gone")) == preset_template("boardroom")


async def test_a_second_upload_of_the_same_name_is_numbered(
    session_factory: SessionFactory,
) -> None:
    themes = library(session_factory)
    asha = await person(session_factory)

    await themes.upload(asha, "Brand.pptx", BRAND)
    second = await themes.upload(asha, "Brand.potx", BRAND)

    assert second.name == "Brand (2)"


async def test_someone_keeps_and_uploads_only_so_many(session_factory: SessionFactory) -> None:
    asha = await person(session_factory)
    full = library(session_factory, most_kept=1)
    await full.upload(asha, "One.pptx", BRAND)
    with pytest.raises(ThemeLibraryFullError):
        await full.upload(asha, "Two.pptx", BRAND)

    ravi = await person(session_factory)
    hurried = library(session_factory, uploads_per_hour=1)
    await hurried.upload(ravi, "One.pptx", BRAND)
    await hurried.remove(ravi, UUID((await hurried.uploaded(ravi))[0].key))
    with pytest.raises(TooManyThemeUploadsError):
        await hurried.upload(ravi, "Two.pptx", BRAND)


async def test_uploads_at_once_dont_pass_the_limit_together(
    session_factory: SessionFactory,
) -> None:
    asha = await person(session_factory)
    themes = library(session_factory, most_kept=1)

    outcomes = await asyncio.gather(
        *(themes.upload(asha, f"{n}.pptx", BRAND) for n in range(3)), return_exceptions=True
    )

    assert sum(isinstance(outcome, ThemeLibraryFullError) for outcome in outcomes) == 2
    assert len(await themes.uploaded(asha)) == 1


def test_the_presets_are_listed_default_first_with_whose_palette_each_is() -> None:
    presets = DeckThemes.presets()

    assert [p.key for p in presets][:2] == ["boardroom", "carbon"]
    assert all(p.credit and p.blurb and not p.uploaded for p in presets)
