"""Code-mixed text that says what was said: Sarvam's Latin-script text, checked word by word
against the native text it came from.

Sarvam writes Hinglish the way people type it ("meeting", not "miting"), but for other languages
it often translates instead: Gujarati "હું અહીં જ છું" ("hun ahin j chhun") comes back as Hindi,
"hun yahan hi hun". So each native word keeps Sarvam's spelling only if that sounds like it, by
its consonants; any other is spelled out here from its letters. A word is then at worst spelled
plainly, never replaced by another word.

India's scripts share one layout in Unicode (a letter sits at the same place in each block), so
one table spells them all; Tamil, which writes g as k and d as t, is only compared more loosely.
"""

import itertools
import re
import unicodedata
from dataclasses import dataclass

_BLOCK_SIZE = 0x80
_FIRST_BLOCK, _LAST_BLOCK = 0x0900, 0x0D7F
_BENGALI, _GURMUKHI, _GUJARATI, _ODIA, _TAMIL = 0x0980, 0x0A00, 0x0A80, 0x0B00, 0x0B80
_TELUGU = 0x0C00
_DEVANAGARI, _MALAYALAM = 0x0900, 0x0D00
_DROP_FINAL_VOWEL = frozenset({_DEVANAGARI, _BENGALI, _GURMUKHI, _GUJARATI})
"""Scripts whose languages don't say the vowel a word's last consonant carries unwritten."""

_VOWELS = {
    0x05: "a", 0x06: "a", 0x07: "i", 0x08: "i", 0x09: "u", 0x0A: "u", 0x0B: "ru", 0x0C: "lu",
    0x0D: "e", 0x0E: "e", 0x0F: "e", 0x10: "ai", 0x11: "o", 0x12: "o", 0x13: "o", 0x14: "au",
    0x60: "ru",
}  # fmt: skip
_CONSONANTS = {
    0x15: "k", 0x16: "kh", 0x17: "g", 0x18: "gh", 0x19: "n",
    0x1A: "ch", 0x1B: "chh", 0x1C: "j", 0x1D: "jh", 0x1E: "nj",
    0x1F: "t", 0x20: "th", 0x21: "d", 0x22: "dh", 0x23: "n",
    0x24: "t", 0x25: "th", 0x26: "d", 0x27: "dh", 0x28: "n", 0x29: "n",
    0x2A: "p", 0x2B: "f", 0x2C: "b", 0x2D: "bh", 0x2E: "m",
    0x2F: "y", 0x30: "r", 0x31: "r", 0x32: "l", 0x33: "l", 0x34: "zh", 0x35: "v",
    0x36: "sh", 0x37: "sh", 0x38: "s", 0x39: "h",
    0x58: "q", 0x59: "kh", 0x5A: "g", 0x5B: "z", 0x5C: "d", 0x5D: "dh", 0x5E: "f", 0x5F: "y",
}  # fmt: skip
_SIGNS = {
    0x3E: "a", 0x3F: "i", 0x40: "i", 0x41: "u", 0x42: "u", 0x43: "ru", 0x44: "ru", 0x45: "e",
    0x46: "e", 0x47: "e", 0x48: "ai", 0x49: "o", 0x4A: "o", 0x4B: "o", 0x4C: "au", 0x57: "au",
}  # fmt: skip
_NASALS = frozenset({0x01, 0x02, 0x70})
_VIRAMA, _NUKTA, _VISARGA = 0x4D, 0x3C, 0x03
_NUKTAS = {"j": "z", "ph": "f", "k": "q"}
_CHILLU = {0x7A: "n", 0x7B: "n", 0x7C: "r", 0x7D: "l", 0x7E: "l", 0x7F: "k"}
"""Malayalam's consonants with no vowel, letters of their own."""
_BENGALI_KHANDA_TA = 0x4E
_DANDAS = {"\N{DEVANAGARI DANDA}": ".", "\N{DEVANAGARI DOUBLE DANDA}": "."}
_JNA = re.compile(
    "([\u091c\u0a9c\u099c\u0b1c])[\u094d\u0acd\u09cd\u0b4d][\u091e\u0a9e\u099e\u0b1e]"
)
"""jña, said "gy" ("gn" in Gujarati), whatever its letters."""
_MALAYALAM_PAIRS = (("റ്റ", "ട്ട"), ("ങ്ങ", "ങ്ഗ"))
"""Doubled letters said as others: "tt" and "ng"."""

_STRAY = 12
"""How far apart, in words, the two texts may drift; bounds the work for a long Utterance."""


def faithful(native: str, latin: str) -> str:
    """`latin`, Sarvam's rewriting of `native`, with every word that isn't the one said spelled
    out from `native`. All of `latin`, if `native` has words in a script not known here."""
    if not all(_is_indic(c) or _is_latin(c) for c in native if c.isalpha()):
        return latin
    said, theirs = native.split(), latin.split()
    kept = _aligned(said, theirs)
    return _capitalised(
        " ".join(
            kept.get(i) or (spelled(word) if _is_indic(word) else word)
            for i, word in enumerate(said)
        )
    )


def _aligned(said: list[str], theirs: list[str]) -> dict[int, str]:
    """The words of `theirs` that are the words said, by their place in `said`: as many as can be
    paired in order. Sarvam may write one word as two ("meeting ma", "Lok Sabha")."""
    ours = [_Said.of(word) for word in said]
    ones = [_Written(word) for word in theirs]
    twos = [_Written(a, b) for a, b in itertools.pairwise(theirs)]
    stray = _STRAY + abs(len(said) - len(theirs))
    best: dict[tuple[int, int], int] = {}
    taken: dict[tuple[int, int], int] = {}
    for i in range(len(said) - 1, -1, -1):
        for j in range(min(len(theirs), i + stray) - 1, max(0, i - stray) - 1, -1):
            score, words = max(
                (best.get((i + 1, j), 0), 0),
                (best.get((i, j + 1), 0), -1),
            )
            for count, candidates in ((1, ones), (2, twos)):
                if j < len(candidates) and ours[i].written_as(candidates[j]):
                    paired = 1 + best.get((i + 1, j + count), 0)
                    if paired >= score:
                        score, words = paired, count
            best[i, j], taken[i, j] = score, words
    kept: dict[int, str] = {}
    i = j = 0
    while (i, j) in taken:
        words = taken[i, j]
        if words > 0:
            kept[i] = " ".join(theirs[j : j + words])
        i += words >= 0
        j += abs(words)
    return kept


def spelled(word: str) -> str:
    """An Indic word in Latin letters, letter by letter, the way it is casually typed."""
    word = _JNA.sub(_gya, unicodedata.normalize("NFC", word))
    for written, heard in _MALAYALAM_PAIRS:
        word = word.replace(written, heard)
    units: list[_Unit] = []
    for char in word:
        if unit := _unit(char):
            units.append(unit)
        elif units:
            units[-1].sign(_offset(char))
    _drop_unsaid_vowels(units, _block(word))
    if _block(word) == _TAMIL:
        _voice_tamil(units)
    ends_in_m = (_block(word) or 0) >= _TELUGU
    return "".join(
        _said(unit, after, ends_in_m=ends_in_m)
        for unit, after in zip(units, [*units[1:], None], strict=True)
    )


class _Unit:
    """One consonant or vowel, with the vowel it carries."""

    def __init__(
        self,
        consonant: str,
        *,
        vowel: str = "",
        carries: bool = False,
        nasal: bool = False,
        other: bool = False,
    ) -> None:
        self.consonant = consonant
        self.vowel = vowel
        self.unwritten = carries
        """It carries the vowel written nowhere ("a"), unless a sign says otherwise."""
        self.nasal = nasal
        self.other = other
        """No letter of an Indic script: punctuation, a digit, Latin."""

    def sign(self, offset: int | None) -> None:
        """A mark on this unit; any other, the doubling mark among them, changes nothing."""
        if offset == _VIRAMA:
            self.unwritten = False
        elif offset == _NUKTA:
            self.consonant = _NUKTAS.get(self.consonant, self.consonant)
        elif offset in _SIGNS:
            self.vowel, self.unwritten = _SIGNS[offset], False

    @property
    def voiced(self) -> bool:
        return bool(self.vowel) or self.unwritten


def _unit(char: str) -> _Unit | None:
    """The consonant or vowel `char` is, or whatever else stands on its own; None for a mark
    on the unit before it."""
    offset = _offset(char)
    if offset is None:
        return _Unit(_DANDAS.get(char, char), other=True)
    if offset in _CONSONANTS and not (_block(char) == _BENGALI and offset == 0x35):
        return _Unit(_CONSONANTS[offset], carries=True)
    if _block(char) == _MALAYALAM and offset in _CHILLU:
        return _Unit(_CHILLU[offset])
    return _vowel_or_mark(offset)


def _vowel_or_mark(offset: int) -> _Unit | None:
    if offset == _BENGALI_KHANDA_TA:
        return _Unit("t")
    if offset in _VOWELS:
        return _Unit("", vowel=_VOWELS[offset])
    if offset in _NASALS:
        return _Unit("n", nasal=True)
    if offset == _VISARGA:
        return _Unit("h")
    if 0x66 <= offset <= 0x6F:
        return _Unit(str(offset - 0x66), other=True)
    return None


def _drop_unsaid_vowels(units: list[_Unit], block: int | None) -> None:
    """Hindi and its neighbours write vowels they don't say: at a word's end ("raam", not
    "raama") and between two syllables ("tamne", not "tamane")."""
    if block not in _DROP_FINAL_VOWEL:
        return
    letters = [unit for unit in units if not unit.other]
    syllables = sum(unit.voiced for unit in letters)
    for i in range(len(letters) - 1, 0, -1):
        unit = letters[i]
        if not unit.unwritten or syllables < 2:
            continue
        last = i == len(letters) - 1
        after = letters[i + 1] if not last else None
        between = letters[i - 1].voiced and after is not None and after.voiced
        if (
            last
            and unit.consonant == "y"
            and (not letters[i - 1].voiced or letters[i - 1].vowel == "i")
        ):
            continue  # "mukhya", "vittiya"
        if last or (between and after is not None and after.consonant and not after.nasal):
            unit.unwritten = False
            syllables -= 1


def _voice_tamil(units: list[_Unit]) -> None:
    """Tamil writes g, d, b and j as k, t, p and ch: a stop is voiced after a nasal or between
    vowels, and ch alone is s."""
    for i, unit in enumerate(units):
        before = units[i - 1] if i else None
        after = units[i + 1] if i + 1 < len(units) else None
        doubled = unit.consonant in {
            near.consonant for near in (before, after) if near is not None and near is not unit
        } and not (unit.voiced and before is not None and before.voiced)
        if doubled:
            continue
        after_nasal = before is not None and not before.voiced and before.consonant in {"n", "m"}
        between = before is not None and before.voiced and unit.voiced
        if unit.consonant == "ch":
            unit.consonant = "j" if after_nasal else "s"
        elif after_nasal or between:
            unit.consonant = {"k": "g", "t": "d", "p": "b"}.get(unit.consonant, unit.consonant)


def _said(unit: _Unit, after: _Unit | None, *, ends_in_m: bool) -> str:
    if unit.nasal and (
        after.consonant[:1] in {"p", "b", "m"}
        if after is not None and not after.other
        else ends_in_m
    ):
        return "m"
    return unit.consonant + (unit.vowel or ("a" if unit.unwritten else ""))


def _gya(match: re.Match[str]) -> str:
    block = _block(match[1]) or _DEVANAGARI
    second = 0x28 if block == _GUJARATI else 0x2F
    return chr(block + 0x17) + chr(block + _VIRAMA) + chr(block + second)


def _block(text: str) -> int | None:
    """The block of the first Indic letter in `text`."""
    for char in text:
        if _FIRST_BLOCK <= ord(char) <= _LAST_BLOCK and char not in _DANDAS:
            return ord(char) // _BLOCK_SIZE * _BLOCK_SIZE
    return None


def _offset(char: str) -> int | None:
    block = _block(char)
    return None if block is None else ord(char) - block


def _is_indic(word: str) -> bool:
    return _block(word) is not None


def _is_latin(char: str) -> bool:
    return unicodedata.name(char, "").startswith("LATIN")


def _bare(word: str) -> str:
    return "".join(c for c in word.casefold() if c.isalnum())


def _capitalised(text: str) -> str:
    """Sentences open with a capital, as Sarvam writes them."""
    return re.sub(r"(^|[.?!]\s+)([a-z])", lambda m: m[1] + m[2].upper(), text)


# Whether two spellings are one word: the same consonants in the same order, and no clash in the
# vowel they end on, with English spelling allowed for.

_SPELLINGS = (
    (r"tion|sion", "Sn"), (r"ck|q", "k"), (r"x", "ks"), (r"ph", "f"), (r"zh", "l"),
    (r"chh|tch|ch", "C"), (r"sh", "s"), (r"th", "T"), (r"([kgjdb])h", r"\1"),
    (r"c(?=[eiy])", "s"), (r"c", "k"), (r"z", "j"), (r"([aeo])w(?![aeiou])", r"\1u"),
    (r"w", "v"), (r"S", "s"), (r"([a-zCT])\1+", r"\1"),
)  # fmt: skip
_SOFT_G = re.compile(r"g(?=[eiy])")
"""English says it as j ("agenda"); in an Indian word it is a g ("karenge")."""
_ALIKE = frozenset({("t", "T"), ("T", "t"), ("d", "T"), ("j", "s")})
"""Said, then written: "तक" and "tak", "the" for "द", "design" for "डिज़ाइन"."""
_TAMIL_ALIKE = str.maketrans({"g": "k", "d": "t", "T": "t", "b": "p", "j": "s", "C": "s", "h": "k"})
_SILENT = frozenset("gkdtrlh")
"""Letters English writes and doesn't say ("right", "schedule", "talk", "badge")."""
_VOWEL_KINDS = {"a": "a", "i": "i", "e": "i", "y": "i", "o": "u", "u": "u"}
_LETTER_NAMES = {
    "A": "e", "B": "bi", "C": "si", "D": "di", "E": "i", "F": "ef", "G": "ji",
    "H": "ech", "I": "ai", "J": "je", "K": "ke", "L": "el", "M": "em", "N": "en",
    "O": "o", "P": "pi", "Q": "kyu", "R": "ar", "S": "es", "T": "ti", "U": "yu",
    "V": "vi", "W": "dablyu", "X": "eks", "Y": "vai", "Z": "jed",
}  # fmt: skip
_INITIALS = re.compile(r"[A-Z]{2,6}(?![A-Za-z])")


class _Written:
    """A word of Sarvam's, or two that may be one said, by its sound."""

    def __init__(self, word: str, joined: str = "") -> None:
        letters, more = _letters(word), _letters(joined)
        self.bare = _bare(word) if not joined else ""
        self.joined = bool(joined)
        self.apart = self.joined and not (word.isalpha() and joined.strip("\"'.,?!:;").isalpha())
        """Punctuation or a figure parts the two, so they were never one word."""
        self.length = len(letters + more)
        rest = _consonants(more).lstrip("-").replace("m", "N").replace("n", "N")
        self.sounds = {
            _consonants(letters) + rest,
            _consonants(_SOFT_G.sub("j", letters)) + rest,
        }
        self.ending = _ending(more or letters)
        self.silent_ending = (more or letters).endswith("e")
        initials = _INITIALS.match(word)
        if initials and not joined:
            named = _letters("".join(_LETTER_NAMES[letter] for letter in initials[0]))
            self.sounds.add(_consonants(named))
            self.ending = ""


@dataclass(frozen=True, slots=True)
class _Said:
    """A native word, by its sound."""

    bare: str
    sound: str | None
    """None if it isn't in an Indic script: it can only be written the same."""
    ending: str
    length: int
    tamil: bool

    @classmethod
    def of(cls, word: str) -> "_Said":
        if not _is_indic(word):
            return cls(_bare(word), None, "", 0, tamil=False)
        letters = _letters(spelled(word))
        tamil = _block(word) == _TAMIL
        return cls("", _consonants(letters), _ending(letters), len(letters), tamil=tamil)

    def written_as(self, theirs: _Written) -> bool:
        if self.sound is None:
            return bool(self.bare) and self.bare == theirs.bare
        if theirs.joined and (theirs.apart or theirs.length > self.length + 2):
            return False
        endings = {self.ending, theirs.ending} - {""}
        if len(endings) == 2 and not theirs.silent_ending:
            return False
        return any(self._sounds_like(self.sound, written) for written in theirs.sounds)

    def _sounds_like(self, said: str, written: str) -> bool:
        if self.tamil:
            said, written = said.translate(_TAMIL_ALIKE), written.translate(_TAMIL_ALIKE)
        # A closing nasal is often left out, or added ("hun", "hu").
        if _alike(_open_ended(said), _open_ended(written)):
            return True
        silent = 1 if len(said) < 5 else 2
        at = 0
        for letter in written:
            if at < len(said) and _alike(said[at], letter):
                at += 1
            elif letter in _SILENT and at > 0 and silent:
                silent -= 1
            else:
                return False
        return at == len(said) and len(said) > 2


def _alike(said: str, written: str) -> bool:
    return len(said) == len(written) and all(
        a == b or (a, b) in _ALIKE for a, b in zip(said, written, strict=True)
    )


def _letters(word: str) -> str:
    folded = unicodedata.normalize("NFD", word.casefold())
    letters = "".join(c for c in folded if "a" <= c <= "z")
    for spelling, sound in _SPELLINGS:
        letters = re.sub(spelling, sound, letters)
    return letters


def _consonants(letters: str) -> str:
    """The consonants, after a "-" if the word opens with a vowel. The first letter keeps m and n
    apart; later they stand for each other, as they do for a nasal vowel."""
    first = letters[:1]
    opening = "-" if first in {"a", "e", "i", "o", "u"} else first
    # Inside a word, y and h only colour a vowel ("kya", "chahiye").
    return opening + re.sub(r"[mn]", "N", re.sub(r"[aeiouyh]", "", letters[1:]))


def _open_ended(consonants: str) -> str:
    return consonants[:1] + consonants[1:].rstrip("N")


def _ending(letters: str) -> str:
    return _VOWEL_KINDS.get(letters[-1:], "")
