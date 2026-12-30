"""Deck Themes (ADR 0022): the Presets and the signed-in person's own uploaded Themes, listed
for the Panel's picker; uploading one, and taking one off the list."""

import base64
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from pydantic import BaseModel

from app.api.deps import CurrentUser, ServicesDep
from app.api.errors import too_large, too_many, wait_for
from app.artifacts import (
    MAX_THEME_BYTES,
    Look,
    ThemeLibraryFullError,
    ThemeNotFoundError,
    ThemeOption,
    TooManyThemeUploadsError,
    UnreadableThemeError,
)

router = APIRouter(prefix="/deck-themes")

NOT_FOUND = "This theme couldn't be found. It may have been removed."


class ThemeView(BaseModel):
    key: str
    """What a Deck's request names it by."""
    name: str
    uploaded: bool
    blurb: str
    credit: str
    look: Look
    thumbnail: str | None
    """An uploaded Theme's first slide as a JPEG `data:` URL, if its file had one."""

    @classmethod
    def of(cls, option: ThemeOption) -> "ThemeView":
        thumbnail = (
            f"data:image/jpeg;base64,{base64.b64encode(option.thumbnail).decode()}"
            if option.thumbnail
            else None
        )
        return cls(
            key=option.key,
            name=option.name,
            uploaded=option.uploaded,
            blurb=option.blurb,
            credit=option.credit,
            look=option.look,
            thumbnail=thumbnail,
        )


class ThemesView(BaseModel):
    presets: list[ThemeView]
    """The default first."""
    uploaded: list[ThemeView]
    """The signed-in person's own, newest first."""


@router.get("")
async def list_deck_themes(user: CurrentUser, services: ServicesDep) -> ThemesView:
    themes = services.deck_themes
    return ThemesView(
        presets=[ThemeView.of(t) for t in themes.presets()],
        uploaded=[ThemeView.of(t) for t in await themes.uploaded(user.id)],
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_deck_theme(
    file: Annotated[UploadFile, File()], user: CurrentUser, services: ServicesDep
) -> ThemeView:
    """Keep the Theme in an uploaded .pptx or .potx for the signed-in person."""
    content = await file.read(MAX_THEME_BYTES + 1)
    if len(content) > MAX_THEME_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, too_large(MAX_THEME_BYTES))
    try:
        theme = await services.deck_themes.upload(user.id, file.filename or "theme.pptx", content)
    except UnreadableThemeError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    except ThemeLibraryFullError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "You have as many themes as CoCall keeps. Remove one you no longer use, then "
            "upload this again.",
        ) from error
    except TooManyThemeUploadsError as error:
        raise too_many(
            error,
            "You've uploaded as many themes as CoCall reads in an hour. "
            f"Please try again {wait_for(error.retry_after_s)}.",
        ) from error
    return ThemeView.of(theme)


@router.delete("/{theme_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_deck_theme(theme_id: UUID, user: CurrentUser, services: ServicesDep) -> None:
    """Off the signed-in person's list; Decks already laid out in it keep it."""
    try:
        await services.deck_themes.remove(user.id, theme_id)
    except ThemeNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND) from error
