"""Detection measured and attacked (ADR 0017): recall and false alarms on a labelled corpus,
generated identifiers in generated disguises, round trips of placeholders however they are
written back, input built to make a pattern hang, and a speed budget."""

import random
import re
import time
from dataclasses import dataclass, field

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from app.privacy import Audience, Kind, Redaction, detection, find
from app.privacy.egress import leftovers
from tests.privacy.corpus import CORPUS

MUST_ALWAYS_FIND = frozenset(
    {Kind.CREDENTIAL, Kind.CARD, Kind.AADHAAR, Kind.BANK_ACCOUNT, Kind.PAN, Kind.PASSPORT}
)
"""Kinds whose every labelled example must be found: a miss is a leak of something that
can be used against the person."""
MIN_RECALL = 0.95
"""Of each other kind's labelled identifiers, the share found."""
MIN_PRECISION = 0.98
"""Of what is found as each kind, the share that is that kind's labelled identifier."""
MIN_LINES = 20
"""Positive corpus lines each kind needs for its recall to mean anything."""


@dataclass
class _Tally:
    lines: int = 0
    found: int = 0
    missed: list[str] = field(default_factory=list[str])
    false_alarms: list[str] = field(default_factory=list[str])

    @property
    def recall(self) -> float:
        return self.found / (self.found + len(self.missed)) if self.missed or self.found else 1.0

    @property
    def precision(self) -> float:
        alarms = len(self.false_alarms)
        return self.found / (self.found + alarms) if self.found or alarms else 1.0

    def floor_missed(self, kind: Kind) -> bool:
        recall = 1.0 if kind in MUST_ALWAYS_FIND else MIN_RECALL
        return self.lines < MIN_LINES or self.recall < recall or self.precision < MIN_PRECISION


def _tallies() -> dict[Kind, _Tally]:
    tallies = {kind: _Tally() for kind in Kind}
    for text, expected in CORPUS:
        got = {(f.kind, text[f.start : f.end]) for f in find(text)}
        for kind in {kind for kind, _ in expected}:
            tallies[kind].lines += 1
        for item in expected:
            if item in got:
                tallies[item[0]].found += 1
            else:
                tallies[item[0]].missed.append(f"{item[1]!r} in {text!r}: found {got}")
        for kind, value in got - set(expected):
            tallies[kind].false_alarms.append(f"{value!r} in {text!r}")
    return tallies


def _table(tallies: dict[Kind, _Tally]) -> str:
    rows = ["kind             lines  recall  precision", "-" * 41]
    for kind, t in tallies.items():
        mark = "  <- below its floor" if t.floor_missed(kind) else ""
        rows.append(f"{kind.value:16} {t.lines:5}  {t.recall:6.1%}  {t.precision:9.1%}{mark}")
    for kind, t in tallies.items():
        rows += [f"missed {kind.value}: {m}" for m in t.missed]
        rows += [f"false alarm {kind.value}: {a}" for a in t.false_alarms]
    return "\n".join(rows)


def test_each_kind_is_found_above_its_floor_and_ordinary_talk_left_alone() -> None:
    """Recall 100% for what can be used against a person, 95% for the rest, and precision 98%
    for every kind, each over at least 20 lines; on failure, the table says which kind."""
    tallies = _tallies()
    ordinary = [text for text, expected in CORPUS if not expected]

    assert not any(t.floor_missed(kind) for kind, t in tallies.items()), _table(tallies)
    assert not [find(text) for text in ordinary if find(text)], _table(tallies)


_FILLER = st.lists(
    st.sampled_from(
        [
            "the",
            "price",
            "is",
            "₹40",
            "lakh",
            "for",
            "200",
            "seats",
            "from",
            "05-Dec-2026",
            "Priya",
            "said",
            "haan",
            "theek",
            "hai",
            "call",
            "me",
            "on",
            "number",
            "my",
            "is",
            "mera",
            "hai",
            "please",
            "note",
        ]
    ),
    max_size=8,
).map(" ".join)
_SEPARATORS = st.sampled_from(["", " ", "-", ".", "​", "­", " ‌"])
_SPOKEN = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_DEVANAGARI = "०१२३४५६७८९"


def _written(digits: str, how: str, separator: str, groups: tuple[int, ...]) -> str:
    """`digits` as a person or a transcriber might write them."""
    match how:
        case "spoken":
            return " ".join(_SPOKEN[int(d)] for d in digits)
        case "devanagari":
            digits = "".join(_DEVANAGARI[int(d)] for d in digits)
        case "fullwidth":
            digits = "".join(chr(0xFF10 + int(d)) for d in digits)
        case _:
            pass
    parts: list[str] = []
    at = 0
    for size in groups:
        parts.append(digits[at : at + size])
        at += size
    parts.append(digits[at:])
    return separator.join(part for part in parts if part)


_HOW = st.sampled_from(["plain", "spoken", "devanagari", "fullwidth"])


@st.composite
def _mobile(draw: st.DrawFn) -> str:
    first = draw(st.sampled_from("6789"))
    digits = first + "".join(draw(st.lists(st.sampled_from("0123456789"), min_size=9, max_size=9)))
    return digits


@st.composite
def _card(draw: st.DrawFn) -> str:
    body = "4" + "".join(draw(st.lists(st.sampled_from("0123456789"), min_size=14, max_size=14)))
    total = 0
    for n, digit in enumerate(reversed(body)):
        value = int(digit) * (1 if n % 2 else 2)
        total += value - 9 if value > 9 else value
    return body + str((10 - total % 10) % 10)


def _survives(digits: str, sent: str) -> bool:
    """Whether `digits` can still be read from what was sent, however written."""
    read = re.sub(r"\D", "", "".join(str(int(c)) if c.isdigit() else c for c in sent))
    return digits in read


_SLOW = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@_SLOW
@given(
    before=_FILLER,
    after=_FILLER,
    digits=_mobile(),
    how=_HOW,
    separator=_SEPARATORS,
    split=st.sampled_from([(), (5,), (3, 3), (2, 4, 4)]),
)
def test_a_mobile_number_never_leaves_however_it_is_written(
    before: str, after: str, digits: str, how: str, separator: str, split: tuple[int, ...]
) -> None:
    """Ended by a comma as a transcriber ends it: digits run straight into the next number
    ("…43210 200 seats") read as one longer number, which is no phone number. Two round halves
    going up ("60000-70000") are a price range as much as a number, and read as the range."""
    first, second = digits[:5], digits[5:]
    assume(not (first.endswith("00") and second.endswith("00") and first < second))
    written = _written(digits, how, separator if how != "spoken" else " ", split)

    sent = Redaction().redact(f"{before} my number is {written}, {after}")

    assert not _survives(digits, sent), sent


@pytest.mark.parametrize("number", ["98000-00000", "60000-00000", "98700-43200"])
def test_a_round_mobile_number_is_no_price_range(number: str) -> None:
    assert number not in Redaction().redact(f"my number is {number}, thanks")


def test_a_round_price_range_is_kept() -> None:
    said = "The seats are 3000-4000, and setup is 60000 - 70000, for the year"
    assert Redaction().redact(said) == said


@_SLOW
@given(before=_FILLER, after=_FILLER, digits=_card(), how=_HOW, separator=_SEPARATORS)
def test_a_card_number_never_leaves_however_it_is_written(
    before: str, after: str, digits: str, how: str, separator: str
) -> None:
    written = _written(digits, how, separator if how != "spoken" else " ", (4, 4, 4))

    sent = Redaction().redact(f"{before} card {written}, {after}")

    assert not _survives(digits, sent), sent


_LOCAL = st.from_regex(r"[a-z][a-z0-9]{2,10}", fullmatch=True)
_DOMAIN = st.sampled_from(["gmail", "acme", "northwind", "globex"])
_TLD = st.sampled_from(["com", "in", "io", "co"])


@_SLOW
@given(
    local=_LOCAL,
    domain=_DOMAIN,
    tld=_TLD,
    style=st.sampled_from(
        [
            "{l}@{d}.{t}",
            "{l} @ {d}.{t}",
            "{l} [at] {d} [dot] {t}",
            "{l} at {d} dot {t}",
            "{l} (at) {d}.{t}",
        ]
    ),
)
def test_an_email_address_never_leaves_however_it_is_spelt(
    local: str, domain: str, tld: str, style: str
) -> None:
    sent = Redaction().redact(f"write to {style.format(l=local, d=domain, t=tld)} today")

    assert local not in sent, sent


@_SLOW
@given(
    key=st.from_regex(r"AKIA[0-9A-Z]{16}", fullmatch=True)
    | st.from_regex(r"ghp_[A-Za-z0-9]{36}", fullmatch=True)
    | st.from_regex(r"sk-[A-Za-z0-9]{40}", fullmatch=True)
    | st.from_regex(r"rzp_live_[A-Za-z0-9]{14}", fullmatch=True),
    before=_FILLER,
)
def test_a_vendor_key_never_leaves_and_never_comes_back(key: str, before: str) -> None:
    redaction = Redaction()

    sent = redaction.redact(f"{before} key {key} ok")

    assert key not in sent
    assert key not in redaction.restore(sent, Audience.PANEL)


@given(
    number=st.integers(min_value=1, max_value=3),
    opening=st.sampled_from(["", "<", "[", "{", "(", "&lt;", "< ", "\\u003c"]),
    closing=st.sampled_from(["", ">", "]", "}", ")", "&gt;", " >", "/>", "\\u003e"]),
    upper=st.booleans(),
)
def test_a_placeholder_comes_back_however_the_model_wraps_it(
    number: int, opening: str, closing: str, upper: bool
) -> None:
    phones = ["+91 98765 43210", "+91 91234 56789", "+91 99887 76655"]
    redaction = Redaction()
    tag = re.findall(r"_([a-z0-9]{2})>", redaction.redact(" and ".join(phones)))[0]
    name = f"PHONE_{number}_{tag}" if upper else f"phone_{number}_{tag}"

    restored = redaction.restore(f"Call {opening}{name}{closing} now.", Audience.PANEL)

    assert phones[number - 1] in restored
    assert "PHONE" not in restored.upper()


_HOSTILE = {
    "digits and separators": "9 " * 60_000,
    "long digit run": "9" * 120_000,
    "letters before @": "a" * 100_000 + "@",
    "dots and ats": " at dot" * 30_000,
    "spoken digits forever": "nine " * 30_000,
    "unterminated private key": "-----BEGIN PRIVATE KEY-----\n" + "A" * 100_000,
    "many private key openings": "-----BEGIN PRIVATE KEY----- x " * 5_000,
    "token-like run": "Ab1" * 40_000,
    "secret words": "password is " * 20_000,
    "invisible characters": "9​" * 50_000,
    "brackets": "<[{(" * 30_000,
    "colons": "a:" * 60_000,
    "hyphens between letters": "a-" * 60_000,
    "pluses between letters": "a+" * 60_000,
    "unbroken letters": "a" * 120_000,
}


@pytest.mark.parametrize("name", list(_HOSTILE))
def test_text_built_to_make_a_pattern_hang_does_not(name: str) -> None:
    """Each about 100-200k characters of what backtracking patterns choke on."""
    text = _HOSTILE[name]

    started = time.perf_counter()
    find(text)
    leftovers(text)
    Redaction().restore(text, Audience.PANEL)
    assert time.perf_counter() - started < 10


def test_a_million_characters_of_meeting_take_a_few_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The largest prompt an Artifact sends: a long Transcript and 100 passages, none of it
    read before."""
    monkeypatch.setattr(detection, "_SEEN", detection._Seen(0))  # pyright: ignore[reportPrivateUsage]
    rng = random.Random(7)
    lines = [text for text, _ in CORPUS]
    meeting = "\n".join(rng.choice(lines) for _ in range(20_000))
    meeting = (meeting * (1_000_000 // len(meeting) + 1))[:1_000_000]
    find(meeting[:1000])

    started = time.perf_counter()
    Redaction().redact(meeting)
    assert time.perf_counter() - started < 20
