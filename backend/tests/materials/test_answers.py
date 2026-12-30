"""An answer from a process that may be hostile: what it carries, and what is refused."""

import json
import pickle
from dataclasses import dataclass
from multiprocessing import Pipe

import pytest

from app.materials import answers

MAX = 1_000


@dataclass(frozen=True, slots=True)
class Page:
    text: str
    picture: bytes | None
    number: int
    tags: tuple[str, ...]


def test_data_arrives_as_it_was_sent() -> None:
    pages = [Page("नमस्ते", b"\x00\xff", 1, ("a", "b")), Page("", None, 2, ())]
    receiving, sending = Pipe(duplex=False)

    answers.send(sending, "result", pages)
    kind, plain = answers.receive(receiving, MAX)

    assert kind == "result"
    assert answers.checked(list[Page], plain) == pages


def test_half_a_surrogate_pair_is_replaced() -> None:
    receiving, sending = Pipe(duplex=False)

    answers.send(sending, "result", "a\ud800b")

    assert answers.receive(receiving, MAX) == ("result", "a?b")


def outline(count: object, value: object) -> bytes:
    return json.dumps(["result", count, value]).encode()


@pytest.mark.parametrize(
    "frames",
    [
        pytest.param([pickle.dumps(["result", 0, []])], id="a pickle"),
        pytest.param([b"[" * 15_000], id="nested too deep"),
        pytest.param([b"[]"], id="no outline"),
        pytest.param([outline("1", None)], id="a count that isn't one"),
        pytest.param([outline(10**12, None)], id="endless contents"),
        pytest.param([outline(0, None)], id="fewer contents than its outline"),
        pytest.param([outline(0, 1)], id="a bare number"),
        pytest.param([outline(1, None), b"t\xff"], id="text that isn't UTF-8"),
        pytest.param([outline(2, [None, None]), b"b" * 600, b"b" * 600], id="too large in all"),
    ],
)
def test_anything_else_is_refused(frames: list[bytes]) -> None:
    receiving, sending = Pipe(duplex=False)
    for frame in frames:
        sending.send_bytes(frame)

    with pytest.raises(answers.BadAnswerError):
        answers.receive(receiving, MAX)


def test_a_sender_that_ends_midway_is_told_apart() -> None:
    receiving, sending = Pipe(duplex=False)
    sending.send_bytes(outline(1, None))
    sending.close()

    with pytest.raises(EOFError):
        answers.receive(receiving, MAX)
