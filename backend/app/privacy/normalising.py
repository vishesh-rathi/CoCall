"""Text as the detectors read it (ADR 0017): what a person, a transcriber or a pasted file
writes to hide or merely garble an identifier, undone, with every character traced back to
where it stands in the original, so the original span is what gets replaced.

- Compatibility forms folded (NFKC): fullwidth digits, ligatures, odd spaces.
- Invisible characters dropped: zero-width spaces and joiners, direction marks, soft hyphens.
  Only in what the detectors read; the text itself keeps them, so Indic script is untouched.
- Any script's digits read as 0-9: Devanagari "९८७", Bengali, Tamil and the rest.
- Digits said as words, as a transcriber writes them: "nine eight seven six five four three
  two one zero", "double nine", in English, Hindi and Hinglish, and in English also in pairs
  ("ninety eight seven sixty five"); only a run long enough to be an identifier, so "one or
  two" stays words.
- Email addresses spelt out: "rahul dot sharma at gmail dot com", "rahul [at] acme [dot] in",
  "rahul @ acme.com".
"""

import bisect
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

_INVISIBLE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b-\u200f\u202a-\u202e"
    r"\u2060-\u206f\u3164\ufeff\uffa0\ufff9-\ufffb\U000e0000-\U000e007f]"
)
"""Characters that render as nothing: zero-width spaces and joiners, direction marks and
overrides, soft hyphens, tag characters."""
_NON_ASCII = re.compile(r"[^\x00-\x7f]+")


@dataclass(frozen=True, slots=True)
class _Edit:
    """`original[start:end]` reads as `replacement`, which starts at `at` in the new text."""

    start: int
    end: int
    replacement: str
    at: int


@dataclass(frozen=True, slots=True)
class _Stage:
    """One rewrite: the text it made, and how to trace a position in it back to its input."""

    text: str
    edits: tuple[_Edit, ...]
    _ats: tuple[int, ...]

    @staticmethod
    def of(text: str, changes: Iterable[tuple[int, int, str]]) -> "_Stage":
        """`text` with each non-overlapping (start, end, replacement) in `changes`, in order."""
        parts: list[str] = []
        edits: list[_Edit] = []
        at = written = 0
        for start, end, replacement in changes:
            parts.append(text[at:start])
            written += start - at
            edits.append(_Edit(start, end, replacement, written))
            parts.append(replacement)
            written += len(replacement)
            at = end
        parts.append(text[at:])
        return _Stage("".join(parts), tuple(edits), tuple(edit.at for edit in edits))

    def start_of(self, position: int) -> int:
        edit = self._edit_at(position)
        if edit is None:
            return position
        if position < edit.at + len(edit.replacement):
            return edit.start
        return edit.end + position - edit.at - len(edit.replacement)

    def end_of(self, position: int) -> int:
        """Where the character before `position` ends in the input."""
        if position == 0:
            return 0
        edit = self._edit_at(position - 1)
        if edit is None:
            return position
        if position - 1 < edit.at + len(edit.replacement):
            return edit.end
        return edit.end + position - edit.at - len(edit.replacement)

    def _edit_at(self, position: int) -> _Edit | None:
        """The last edit starting at or before `position`."""
        n = bisect.bisect_right(self._ats, position) - 1
        return self.edits[n] if n >= 0 else None


@dataclass(frozen=True, slots=True)
class Normalised:
    """`text`, read from `original` through `stages`, first to last."""

    original: str
    text: str
    stages: tuple[_Stage, ...]

    def span(self, start: int, end: int) -> tuple[int, int]:
        """The original span that `text[start:end]` was read from."""
        if start >= end:
            for stage in reversed(self.stages):
                start = stage.start_of(start)
            return start, start
        for stage in reversed(self.stages):
            start, end = stage.start_of(start), stage.end_of(end)
        return start, end


def normalised(text: str) -> Normalised:
    stages: list[_Stage] = []
    current = text
    for changes in (_characters, _spoken_digits, _spelt_emails):
        stage = _Stage.of(current, changes(current))
        if stage.edits:
            stages.append(stage)
            current = stage.text
    return Normalised(text, current, tuple(stages))


def _characters(text: str) -> Iterator[tuple[int, int, str]]:
    """Each run of non-ASCII characters that reads differently, as it reads."""
    for run in _NON_ASCII.finditer(text):
        read = _INVISIBLE.sub("", run[0])
        read = "".join(_folded(character) for character in read)
        if read != run[0]:
            yield run.start(), run.end(), read


def _folded(character: str) -> str:
    if unicodedata.category(character) == "Cf":
        return ""
    digit = unicodedata.decimal(character, None)
    if digit is not None:
        return str(digit)
    return unicodedata.normalize("NFKC", character)


def _rewrites(
    text: str, pattern: re.Pattern[str], replace: Callable[[re.Match[str]], str | None]
) -> Iterator[tuple[int, int, str]]:
    for match in pattern.finditer(text):
        replacement = replace(match)
        if replacement is not None:
            yield match.start(), match.end(), replacement


_DIGIT_WORDS = {
    **dict.fromkeys(["zero", "oh", "o", "shunya", "sunya", "शून्य", "जीरो", "ज़ीरो"], "0"),
    **dict.fromkeys(["one", "ek", "एक", "वन"], "1"),
    **dict.fromkeys(["two", "do", "दो", "टू"], "2"),
    **dict.fromkeys(["three", "teen", "tin", "तीन", "थ्री"], "3"),
    **dict.fromkeys(["four", "char", "chaar", "चार", "फोर"], "4"),
    **dict.fromkeys(["five", "paanch", "panch", "पांच", "पाँच", "फाइव"], "5"),
    **dict.fromkeys(["six", "chhe", "chhah", "che", "छह", "छः", "छे", "सिक्स"], "6"),
    **dict.fromkeys(["seven", "saat", "sat", "सात", "सेवन"], "7"),
    **dict.fromkeys(["eight", "aath", "aat", "आठ", "एट"], "8"),
    **dict.fromkeys(["nine", "nau", "nao", "नौ", "नाइन"], "9"),
}
_TEENS = (
    *("ten", "eleven", "twelve", "thirteen", "fourteen"),
    *("fifteen", "sixteen", "seventeen", "eighteen", "nineteen"),
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_PAIR_WORDS = {word: str(n) for n, word in enumerate(_TEENS, start=10)} | {
    word: str(n) for n, word in zip(range(20, 100, 10), _TENS, strict=True)
}
_PAIRED_DIGITS = 10
"""Digits a run with a word for two of them ("ninety eight seven sixty five") must come to:
"twenty, thirty or forty" is prose, and the numbers people say in pairs are phone numbers and
longer."""
_REPEATS = {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3}
_SPOKEN_DIGITS = 6
"""Digits a spoken run must come to before it is read as a number: shorter runs are prose
("one or two", "do teen din"), and the shortest identifier worth hiding (an OTP) is six."""
_WORD = "|".join(
    sorted(map(re.escape, [*_DIGIT_WORDS, *_PAIR_WORDS, *_REPEATS]), key=len, reverse=True)
)
_SPOKEN_RUN = re.compile(
    rf"(?<![^\W_])(?:{_WORD}|\d++)(?:[\s,.-]{{1,3}}(?:{_WORD}|\d++))+(?![^\W_])",
    re.IGNORECASE,
)
_SPOKEN_PART = re.compile(rf"{_WORD}|\d+", re.IGNORECASE)


def _spoken_digits(text: str) -> Iterator[tuple[int, int, str]]:
    return _rewrites(text, _SPOKEN_RUN, _digits_said)


def _digits_said(match: re.Match[str]) -> str | None:
    """The digits a run of digit words says, or None if it says too few to be one number, or
    is written in digits only (the detectors read those as they are)."""
    words = [part.casefold() for part in _SPOKEN_PART.findall(match[0])]
    if all(word.isdigit() for word in words):
        return None
    digits: list[str] = []
    repeat = 1
    tens = False
    for word in words:
        if word in _REPEATS:
            repeat, tens = _REPEATS[word], False
            continue
        said = word if word.isdigit() else _PAIR_WORDS.get(word) or _DIGIT_WORDS[word]
        if tens and word in _DIGIT_WORDS and said != "0":
            digits[-1] = digits[-1][0] + said  # "ninety eight" is 98, not 90 8
        else:
            digits.append(said[0] * repeat + said[1:])
        repeat, tens = 1, word in _TENS
    said = "".join(digits)
    if _label_before_numbers(words, said):
        return None
    needed = _PAIRED_DIGITS if any(word in _PAIR_WORDS for word in words) else _SPOKEN_DIGITS
    return said if len(said) >= needed else None


def _label_before_numbers(words: list[str], said: str) -> bool:
    """ "Plan one 24999, 49999": a word that numbers a thing, then numbers of their own, not one
    number said in part in words."""
    return (
        words[0] in _DIGIT_WORDS
        and all(word.isdigit() for word in words[1:])
        and len(said) > _PAIRED_DIGITS
    )


_AT = r"(?:\s*[\[({<]\s*at\s*[\])}>]\s*|\s+@\s*|\s*@\s+|\s+at\s+)"
_DOT = r"(?:\s*[\[({<]\s*dot\s*[\])}>]\s*|\s+dot\s+|\s*\.\s*)"
_DOT_RE = re.compile(_DOT, re.IGNORECASE)
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?"
_LOCAL = "[a-z0-9_+-]"
"""Bounded wherever it repeats: a match may start after every "-" and "+", so without a bound
"a-a-a-…" takes quadratic time."""
_SPELT_EMAIL = re.compile(
    rf"(?<![\w.@])(?P<local>[a-z0-9]{_LOCAL}{{0,63}}(?:{_DOT}{_LOCAL}{{1,64}}){{0,3}})"
    rf"(?P<at>{_AT})(?P<domain>{_LABEL}(?:{_DOT}{_LABEL}){{1,3}})(?![\w@])",
    re.IGNORECASE,
)
_SPOKEN_AT = re.compile(r"^\s+at\s+$", re.IGNORECASE)
_TLDS = frozenset(
    [
        "com",
        "in",
        "org",
        "net",
        "io",
        "co",
        "ai",
        "uk",
        "us",
        "edu",
        "gov",
        "biz",
        "info",
        "me",
        "app",
        "dev",
        "tech",
        "xyz",
        "sg",
        "ae",
        "au",
        "ca",
        "de",
    ]
)
_MAIL_PROVIDERS = frozenset(
    [
        "gmail",
        "googlemail",
        "yahoo",
        "ymail",
        "outlook",
        "hotmail",
        "live",
        "msn",
        "icloud",
        "me",
        "rediffmail",
        "rediff",
        "proton",
        "protonmail",
        "zoho",
        "aol",
        "gmx",
        "yandex",
    ]
)


def _spelt_emails(text: str) -> Iterator[tuple[int, int, str]]:
    """Each address spelt out in `text`, as written. Its domain ends at the last label that is
    a top-level domain, so the sentence after an address ("globex.com. Ravi said") is no part
    of it; the search goes on right after that label."""
    at = 0
    while match := _SPELT_EMAIL.search(text, at):
        at = match.end()
        domain = match["domain"]
        labels = _DOT_RE.split(domain)
        ends = [dot.start() for dot in _DOT_RE.finditer(domain)] + [len(domain)]
        for n in range(len(labels), 1, -1):
            end = match.start("domain") + ends[n - 1]
            address = _email_spelt(match, labels[:n], text[match.start() : end])
            if address is not None:
                yield match.start(), end, address
                at = end
                break


def _email_spelt(match: re.Match[str], labels: list[str], written: str) -> str | None:
    """The address `match` spells out with the domain `labels`, `written` as it is, or None if
    it is only prose: "meet at Taj dot com" is not an address, so a plain "at" counts only
    before a mail provider or a spoken "dot"."""
    if labels[-1].casefold() not in _TLDS:
        return None
    spoken = re.search(r"\bdot\b", written, re.IGNORECASE) is not None
    if _SPOKEN_AT.match(match["at"]) and not (spoken or labels[0].casefold() in _MAIL_PROVIDERS):
        return None
    local = ".".join(_DOT_RE.split(match["local"]))
    return f"{local}@{'.'.join(labels)}"
