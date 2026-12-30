"""An upload is read in the sandbox: what it gives back, and how a read that is stopped is
worded for the uploader."""

from dataclasses import replace

import pytest

from app.materials import MaterialLimits
from app.materials.errors import UnreadableMaterialError
from app.materials.reading import read_safely
from app.materials.sandbox import SandboxLimits
from tests.materials.files import a_pdf

LIMITS = MaterialLimits()


async def test_an_upload_is_read_into_parts_and_text() -> None:
    read = await read_safely("pricing.pdf", a_pdf("Pro costs $49.", "Teams get SSO."), LIMITS)

    assert [part.location for part in read.parts] == ["page 1", "page 2"]
    assert "Pro costs $49." in read.text
    assert "Teams get SSO." in read.text


async def test_a_refusal_comes_back_as_the_reader_worded_it() -> None:
    with pytest.raises(UnreadableMaterialError, match=r"pricing\.pdf"):
        await read_safely("pricing.pdf", b"\x89PNG\r\n\x1a\n" + b"\0" * 64, LIMITS)


async def test_a_read_past_its_time_says_the_file_is_too_complex() -> None:
    no_time = replace(LIMITS, sandbox=SandboxLimits(timeout_s=0.0))

    with pytest.raises(UnreadableMaterialError, match="too complex for CoCall to read"):
        await read_safely("pricing.pdf", a_pdf("Pro costs $49."), no_time)
