"""How a sandboxed read's answer reaches the server: as data, never as code.

The process that read an untrusted file may have been taken over by it, so nothing it sends is
trusted. A pickle could run anything here as it is opened. Instead an answer is a small JSON
outline, then each text and byte string on its own, and is checked against the type expected.
Every size is bounded, so an answer can't fill the server's memory either.
"""

import json
from collections.abc import Iterator
from multiprocessing.connection import Connection
from typing import Any, cast

from pydantic import TypeAdapter, ValidationError

_MAX_OUTLINE_BYTES = 4 * 1024**2
_MAX_CONTENTS = 1_000_000
_TEXT, _BYTES = b"t", b"b"


class BadAnswerError(ValueError):
    """What arrived isn't an answer of the type expected."""


def send(connection: Connection, kind: str, value: object) -> None:
    """Send `value`: plain data, or dataclasses of it."""
    contents: list[bytes] = []
    plain = TypeAdapter[object](type(value)).dump_python(value)
    outline = _outlined(plain, contents)
    connection.send_bytes(json.dumps([kind, len(contents), outline]).encode())
    for content in contents:
        connection.send_bytes(content)


def receive(connection: Connection, max_bytes: int) -> tuple[str, object]:
    """The kind and the plain data sent; `checked` makes it the type expected. Raises EOFError if
    the sender ended first, BadAnswerError for anything `send` wouldn't send."""
    try:
        kind, count, outline = json.loads(connection.recv_bytes(_MAX_OUTLINE_BYTES))
        if not isinstance(kind, str) or not isinstance(count, int) or count > _MAX_CONTENTS:
            raise BadAnswerError("Not an answer's outline")
        contents: list[str | bytes] = []
        for _ in range(count):
            content = connection.recv_bytes(max_bytes)
            max_bytes -= len(content)
            contents.append(content[1:].decode() if content[:1] == _TEXT else content[1:])
        return kind, _filled(outline, iter(contents))
    except EOFError:
        raise
    except (OSError, ValueError, TypeError, RecursionError, StopIteration) as error:
        raise BadAnswerError(f"Not an answer ({type(error).__name__})") from None


def checked[T](expected: type[T], plain: object) -> T:
    """`plain` as an `expected`. Raises BadAnswerError if it isn't one."""
    try:
        return TypeAdapter(expected).validate_python(plain)
    except ValidationError:
        raise BadAnswerError(f"Not a {expected}") from None


def _outlined(value: Any, contents: list[bytes]) -> Any:
    """`value` with each text and byte string moved to `contents`, null in its place, and
    anything else that isn't a container under an empty key, to tell it from those."""
    match value:
        case str():
            # A PDF can yield half a surrogate pair, which no text may hold.
            contents.append(_TEXT + value.encode(errors="replace"))
            return None
        case bytes():
            contents.append(_BYTES + value)
            return None
        case dict():
            items = cast(dict[str, Any], value).items()
            return {key: _outlined(item, contents) for key, item in items}
        case list() | tuple():
            return [_outlined(item, contents) for item in cast(list[Any], value)]
        case _:
            return {"": value}


def _filled(outline: Any, contents: Iterator[str | bytes]) -> Any:
    """`_outlined` undone."""
    match outline:
        case None:
            return next(contents)
        case {"": value}:
            return value
        case dict():
            items = cast(dict[str, Any], outline).items()
            return {key: _filled(item, contents) for key, item in items}
        case list():
            return [_filled(item, contents) for item in cast(list[Any], outline)]
        case _:
            raise BadAnswerError("Not an answer's outline")
