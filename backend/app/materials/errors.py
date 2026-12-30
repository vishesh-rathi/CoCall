"""Why an upload was refused, worded for the person who uploaded it.

Every message here is shown as is in the Materials card: plain language, what went wrong and what
to do next, never a parser's error or a technical term. What actually failed goes to the log.
"""

from app.core.rate_limit import RateLimitedError

ACCEPTED_KINDS = "a PDF, Word, PowerPoint, Excel, CSV, text or Markdown file"


class UnreadableMaterialError(ValueError):
    """The file can't be taken as a Material. Its message is for the uploader (see the module)."""


class TooManyUploadsError(RateLimitedError):
    """The person uploaded `MaterialLimits.uploads_per_hour` Materials in the last hour."""

    def __init__(self, retry_after_s: float) -> None:
        super().__init__("Too many uploads", retry_after_s)


def quoted(filename: str) -> str:
    return f"“{filename}”"


def damaged(filename: str) -> UnreadableMaterialError:
    return UnreadableMaterialError(
        f"{quoted(filename)} seems to be damaged, so CoCall couldn't open it. Open it on your "
        "computer, save a fresh copy and upload that."
    )


def too_heavy(filename: str) -> UnreadableMaterialError:
    """Reading it took too long or too much memory."""
    return UnreadableMaterialError(
        f"{quoted(filename)} is too complex for CoCall to read. Split it into smaller files, or "
        "save it as a PDF, and upload that."
    )


def password_protected(filename: str) -> UnreadableMaterialError:
    return UnreadableMaterialError(
        f"{quoted(filename)} is password-protected, so CoCall can't read it. Remove the "
        "password, save it and upload it again."
    )


def nothing_readable(filename: str, *, pictures: bool) -> UnreadableMaterialError:
    what = "text or pictures" if pictures else "text"
    return UnreadableMaterialError(
        f"CoCall couldn't find any {what} in {quoted(filename)}. Check it's the file you meant "
        "to upload."
    )
