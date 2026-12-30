"""Placeholders for identifiers and credentials in one model request, and their way back
(ADR 0017).

`Redaction.redact` replaces each identifier with a numbered placeholder of its kind, tagged
with a short code drawn for this request ("<PHONE_1_k7>"). One value always gets the same
placeholder, in whatever format it was written ("+91 98765 43210" and "9876543210" alike), so
the model can still tell two numbers apart and refer to each. `restore` puts the values back
into what the model wrote, for the audience it is written for, so answers read exactly as
before. What `policy.POLICY` says comes first: a kind redacted (a credential) has no value
kept and reads "[credential withheld]" or "[withheld]"; a kind not restored for the audience
(an Aadhaar number, for the whole meeting) reads "[withheld]". Then:
- a placeholder without this request's tag (one a person typed into the meeting, or one the
  model made up) reads "[withheld]": people's text goes to the model as written, and nothing in
  it can be restored to someone else's number;
- an identifier the model wrote itself, which was in no input (an invented phone number, a key
  it remembered), reads "[withheld]".

A placeholder comes back however the model writes it: in any case, in any brackets or none,
HTML- or JSON-escaped ("phone_1_k7", "{PHONE_1_k7}", "&lt;PHONE_1_k7&gt;"), so no placeholder
text is ever left in what a person reads. A value the model writes out comes back if the input
held it in any format ("98765 43210" for "+91 98765 43210").

After the detectors, `egress` looks again, independently, at what is about to leave; anything
it finds is replaced too, and counted in `caught`.

`Restorer` does the same for streamed text, a sentence at a time, so a placeholder or a phone
number split across chunks is still recognised whole.
"""

import hashlib
import re
import secrets
import string
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable, Mapping
from typing import cast

from app.privacy.detection import Found, Kind, find
from app.privacy.egress import leftovers
from app.privacy.normalising import normalised
from app.privacy.policy import POLICY, Action, Audience, Destination, Policy

CREDENTIAL_WITHHELD = "[credential withheld]"
WITHHELD = "[withheld]"

_KINDS = "|".join(sorted((kind.value for kind in Kind), key=len, reverse=True))
_OPEN = r"(?:<|&lt;|\\u003c|\\x3c|\[|\{|\(|\u2039|\u27e8)"
_CLOSE = r"(?:/?>|&gt;|\\u003e|\\x3e|\]|\}|\)|\u203a|\u27e9)"
_PLACEHOLDER = re.compile(
    rf"(?:{_OPEN}\s*|(?<![A-Za-z0-9]))({_KINDS})_(\d{{1,4}})(?:_([a-z0-9]{{2}}))?(?![A-Za-z0-9])"
    rf"(?:\s*/?\s*{_CLOSE})?",
    re.IGNORECASE,
)
"""A placeholder as the model may write it back: "<PHONE_1_k7>", "[PHONE_1_k7]", "< phone_1_K7 >",
"PHONE_1_k7", "<PHONE_1_k7/>", "&lt;PHONE_1_k7&gt;", "\\u003cPHONE_1_k7\\u003e"; or untagged
("<PHONE_1>"), as a person may type one."""

_TAG_ALPHABET = string.ascii_lowercase + string.digits
_TAG_LENGTH = 2
_NATIONAL_DIGITS = 10
"""Digits of a phone number within its country (India's, and most others' longest)."""
_NUMBER = re.compile(r"\d(?:[\d\s\-().]*\d)?")
"""Digits, spaced or grouped however they are written."""
_TOKEN = re.compile(r"(?<!\S)[^\s\d@]*[\d@]\S*")
"""A word that could hold an identifier: one with a digit or an "@". Tried only at a word's start,
so a long unbroken run stays linear."""


def _squeezed(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def _forms(canonical: str) -> Iterable[str]:
    """`canonical` and, for a number longer than a phone's national digits, those digits
    (without the country code or trunk 0)."""
    if not canonical:
        return ()
    if canonical.isdigit() and len(canonical) > _NATIONAL_DIGITS:
        return (canonical, canonical[-_NATIONAL_DIGITS:])
    return (canonical,)


def _identity(text: str) -> tuple[str, ...]:
    """The forms by which `text` is the same value in any format: read as the detectors read it,
    cased alike, with only its letters and digits, so "+91 98765-43210" is "919876543210" and
    "9876543210" in any input or answer."""
    return tuple(_forms(_squeezed(normalised(text).text)))


def _key(kind: Kind, identity: tuple[str, ...]) -> str | None:
    """What makes two values of `kind` one: a phone's national digits, otherwise its form."""
    if not identity:
        return None
    return identity[-1] if kind is Kind.PHONE else identity[0]


def may_go(text: str, destination: Destination, policy: Policy = POLICY) -> bool:
    """Whether `text` may go whole to `destination`, like a web search query a model wrote from
    placeholders that came back as the values: it holds nothing the policy blocks there, nor
    what one was withheld as, nor a placeholder."""
    return (
        WITHHELD not in text
        and CREDENTIAL_WITHHELD not in text
        and not _PLACEHOLDER.search(text)
        and all(policy.action(f.kind, destination) is not Action.BLOCK for f in find(text))
    )


def _blanked(match: re.Match[str]) -> str:
    """A placeholder hidden from detection, in place: "PHONE" in one is no context word for
    the number beside it."""
    return "|" * len(match[0])


class _Redacted:
    """Hashes of the texts redaction made lately, so the telemetry mask doesn't read again what
    has just been read whole (a model request's Transcript)."""

    def __init__(self, size: int) -> None:
        self._size = size
        self._hashes: OrderedDict[bytes, None] = OrderedDict()
        self._lock = threading.Lock()

    def add(self, text: str) -> None:
        with self._lock:
            self._hashes[_hash(text)] = None
            if len(self._hashes) > self._size:
                self._hashes.popitem(last=False)

    def __contains__(self, text: str) -> bool:
        with self._lock:
            return _hash(text) in self._hashes


def _hash(text: str) -> bytes:
    return hashlib.blake2b(text.encode(), digest_size=16).digest()


_REDACTED = _Redacted(10_000)


def masked(value: object, policy: Policy = POLICY) -> object:
    """`value`, plain data on its way to telemetry, with every string in it redacted as the
    policy has it for `Destination.TELEMETRY`, one Redaction for the whole of it. A string
    redaction made lately (a model request) is left as it is: it was read whole already."""
    redaction = Redaction(policy=policy, destination=Destination.TELEMETRY)

    def mask(item: object) -> object:
        match item:
            case str():
                return item if item in _REDACTED else redaction.redact(item)
            case Mapping():
                pairs = cast(Mapping[object, object], item).items()
                return {key: mask(nested) for key, nested in pairs}
            case list() | tuple():
                return [mask(nested) for nested in cast(list[object], item)]
            case _:
                return item

    return mask(value)


class Redaction:
    """The placeholders of one request to `destination`, shared by all its parts (system
    prompt, prompt)."""

    def __init__(
        self,
        finder: Callable[[str], list[Found]] | None = None,
        *,
        policy: Policy = POLICY,
        destination: Destination = Destination.MODEL,
    ) -> None:
        self._find = finder or find
        self._policy = policy
        self._destination = destination
        self._tag = "".join(secrets.choice(_TAG_ALPHABET) for _ in range(_TAG_LENGTH))
        self._values: dict[tuple[Kind, int], str] = {}
        """What each placeholder stands for, redacted kinds aside: their values are never kept."""
        self._numbers: dict[tuple[Kind, str], int] = {}
        """Each value's placeholder number, by the value's identity in any format."""
        self._counts: Counter[Kind] = Counter()
        self._seen: set[str] = set()
        """The identity of everything in the inputs that could be an identifier; the texts sent
        are added to it only when something is first restored (`_sent`)."""
        self._sent: list[str] = []
        self._caught: Counter[Kind] = Counter()

    @property
    def redacted(self) -> bool:
        """Whether anything was replaced."""
        return bool(self._counts)

    def kinds(self) -> Counter[Kind]:
        """How many distinct values of each kind were replaced: for logs, which never carry the
        values themselves."""
        return Counter(self._counts)

    def caught(self) -> Counter[Kind]:
        """What the last look (`egress`) found that the detectors missed, by kind: each one a
        gap in detection to close."""
        return Counter(self._caught)

    def redact(self, text: str) -> str:
        """`text` with every identifier and credential replaced by its placeholder."""
        redacted = self._replaced(text, self._find(text))
        missed = leftovers(redacted)
        self._caught.update(found.kind for found in missed)
        redacted = self._replaced(redacted, missed)
        self._sent.append(redacted)
        _REDACTED.add(redacted)
        return redacted

    def prepare_to_restore(self) -> None:
        """Note what in each text sent could be an identifier, so the model writing it back
        (with a context word that makes it read as one) isn't taken for an invention.
        Credentials are already replaced, so none is kept.

        `restore` does this itself; a caller on the event loop does it first, in a thread."""
        for sent in self._sent:
            read = normalised(sent).text
            for pattern in (_NUMBER, _TOKEN):
                for match in pattern.finditer(read):
                    self._seen.update(_forms(_squeezed(match[0])))
        self._sent.clear()

    def _replaced(self, text: str, found: list[Found]) -> str:
        parts: list[str] = []
        at = 0
        for each in found:
            parts.append(text[at : each.start])
            parts.append(self._placeholder(each.kind, text[each.start : each.end]))
            at = each.end
        parts.append(text[at:])
        return "".join(parts)

    def restore(self, text: str, audience: Audience) -> str:
        """What the model wrote for `audience`, with its placeholders back as their values if
        the audience may read them, and any identifier it made up itself withheld."""
        return _PLACEHOLDER.sub(
            lambda match: self._value_of(match, audience), self._inspected(text, audience)
        )

    def restorer(self, audience: Audience) -> "Restorer":
        return Restorer(self, audience)

    def _placeholder(self, kind: Kind, value: str) -> str:
        action = self._policy.action(kind, self._destination)
        if action is Action.BLOCK:
            raise ValueError(f"{kind.value} can't go to {self._destination.value} at all")
        if action is Action.REDACT:
            self._counts[kind] += 1
            return self._written(kind, self._counts[kind])
        identity = _identity(value)
        self._seen.update(identity)
        key = (kind, _key(kind, identity) or value)
        if key not in self._numbers:
            self._counts[kind] += 1
            self._numbers[key] = self._counts[kind]
            self._values[kind, self._counts[kind]] = value
        return self._written(kind, self._numbers[key])

    def _written(self, kind: Kind, number: int) -> str:
        return f"<{kind.value}_{number}_{self._tag}>"

    def _value_of(self, match: re.Match[str], audience: Audience) -> str:
        kind = Kind(match[1].upper())
        if kind is Kind.CREDENTIAL:
            return CREDENTIAL_WITHHELD
        if (match[3] or "").casefold() != self._tag or not self._policy.restores(kind, audience):
            return WITHHELD
        return self._values.get((kind, int(match[2])), WITHHELD)

    def _inspected(self, text: str, audience: Audience) -> str:
        """`text` with every identifier the model wrote out itself withheld, unless an input
        held it in some format (or held it without the context word that makes it read as an
        identifier now) and `audience` may read its kind. A credential is withheld whatever its
        source."""
        self.prepare_to_restore()
        parts: list[str] = []
        at = 0
        for found in self._find(_PLACEHOLDER.sub(_blanked, text)):
            value = text[found.start : found.end]
            if self._policy.restores(found.kind, audience) and not self._seen.isdisjoint(
                _identity(value)
            ):
                continue
            parts.append(text[at : found.start])
            parts.append(CREDENTIAL_WITHHELD if found.kind is Kind.CREDENTIAL else WITHHELD)
            at = found.end
        parts.append(text[at:])
        return "".join(parts)


_SENTENCE_END = re.compile(r"(?:[.!?\u2026\u0964\u0965][\"'\u201d\u2019)\]]*\s+|\n)")
"""The end of a sentence ("।" too): nothing to recognise spans one."""
_HOLD_MAX = 600
"""Characters held back at most while waiting for a sentence to end; then they go anyway."""
_OPEN_TAIL = re.compile(r"(?:<|&lt;)[^<>&]*$|&[a-z]*$|[+\d][\d\s\-().]*$")
"""The end of held text that may be the start of a placeholder or of a number."""


def _cut(held: str) -> int:
    """Where to cut `held`, which has no sentence end: at the last space before anything that
    may be the start of a placeholder or a number; if there's none, all of it goes."""
    tail = _OPEN_TAIL.search(held)
    safe = held[: tail.start()] if tail else held
    return safe.rfind(" ") + 1 or len(safe) or len(held)


class Restorer:
    """`Redaction.restore` for text written a chunk at a time: what `feed` returns is restored
    whole sentences; `flush` returns the rest once the stream ends."""

    def __init__(self, redaction: Redaction, audience: Audience) -> None:
        self._redaction = redaction
        self._audience = audience
        self._held = ""

    def feed(self, chunk: str) -> str:
        self._held += chunk
        end = 0
        for match in _SENTENCE_END.finditer(self._held):
            end = match.end()
        if end == 0 and len(self._held) < _HOLD_MAX:
            return ""
        if end == 0:
            end = _cut(self._held)
        ready, self._held = self._held[:end], self._held[end:]
        return self._redaction.restore(ready, self._audience)

    def flush(self) -> str:
        rest, self._held = self._held, ""
        return self._redaction.restore(rest, self._audience) if rest else ""
