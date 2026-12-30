"""Validated shapes for what people type into the frontend; routes take these, not bare str."""

from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints

from app.accounts import normalize_email

EmailAddress = Annotated[
    str,
    AfterValidator(normalize_email),
    Field(pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s.]+\s*$", max_length=320),
]
ClientName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
"""The company a call is with; empty for none."""
MeetingUrl = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^https://\S+$", max_length=2048)
]
