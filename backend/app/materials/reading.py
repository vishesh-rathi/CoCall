"""An uploaded file checked, split into parts and its text read, in the sandbox (`sandbox`), so
a hostile file stalls or exhausts only the process reading it.

Everything that parses the file's contents runs here, before anything is stored or any cloud
service is paid for. `read_upload` is what the child process runs; `read_safely` runs it there.
Likewise each function here that reads: it is CPU-bound and fed untrusted bytes, so it is run only
through its `_safely` twin, within `limits.sandbox`. All raise UnreadableMaterialError, worded for
the uploader, whatever stops the read.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from app.materials import sandbox
from app.materials.conversion import material_text, part_text
from app.materials.documents import Part, split_into_parts
from app.materials.errors import UnreadableMaterialError, damaged, too_heavy
from app.materials.safety import MaterialLimits, check_upload

log = logging.getLogger(__name__)

sandbox.preload(__name__)


@dataclass(frozen=True, slots=True)
class Read:
    parts: list[Part] = field(default_factory=list[Part])
    """What the Knowledge Base indexes, one per page, slide or sheet."""
    text: str = ""
    """All of its text, for picking keyterms; "" for pictures only."""


def read_upload(filename: str, content: bytes, limits: MaterialLimits) -> Read:
    """`check_upload`, then the parts and the text."""
    check_upload(filename, content, limits)
    parts = split_into_parts(filename, content, limits)
    return Read(parts, material_text(filename, content))


def read_part_texts(filename: str, content: bytes, limits: MaterialLimits) -> list[str]:
    """Each part's text, as the injection screen reads it."""
    check_upload(filename, content, limits)
    return [part_text(part) for part in split_into_parts(filename, content, limits)]


def read_text(filename: str, content: bytes, limits: MaterialLimits) -> str:
    """`check_upload`, then just the file's text: for a file that is read, never indexed, such as
    a Deck's Outline."""
    check_upload(filename, content, limits)
    return material_text(filename, content)


async def read_safely(filename: str, content: bytes, limits: MaterialLimits) -> Read:
    return await in_sandbox(read_upload, filename, content, limits, returns=Read)


async def read_part_texts_safely(
    filename: str, content: bytes, limits: MaterialLimits
) -> list[str]:
    return await in_sandbox(read_part_texts, filename, content, limits, returns=list[str])


async def read_text_safely(filename: str, content: bytes, limits: MaterialLimits) -> str:
    return await in_sandbox(read_text, filename, content, limits, returns=str)


async def in_sandbox[T](
    read: Callable[[str, bytes, MaterialLimits], T],
    filename: str,
    content: bytes,
    limits: MaterialLimits,
    *,
    returns: type[T],
) -> T:
    """`read(filename, content, limits)` in a child process, within `limits.sandbox`, for any
    reader of untrusted uploads (`sandbox`). Raises UnreadableMaterialError, worded for the
    uploader, whatever stops it."""
    try:
        return await sandbox.run(
            read,
            filename,
            content,
            limits,
            returns=returns,
            limits=limits.sandbox,
            refusal=UnreadableMaterialError,
        )
    except (sandbox.SandboxTimeoutError, sandbox.SandboxMemoryError) as error:
        log.warning("Gave up reading an upload (%s): %s", type(error).__name__, error)
        raise too_heavy(filename) from None
    except sandbox.SandboxError as error:
        log.warning("Couldn't read an upload: %s", error)
        raise damaged(filename) from None
