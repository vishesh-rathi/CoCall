"""The Wake Phrase in transcribed text, whatever script Sarvam wrote it in.

"Hey CoCall" (or Hi, OK, Okay, Arre) at the start of a sentence, or "CoCall" there followed by a
pause or punctuation. The name is compared on a normalised form (case, spaces and hyphens
dropped) and may be one edit away from a known rendering, starting with the same letter, so
"cocal" and "कोकल" count but "local", "लोकल" and "cold call" don't.

Without a greeting or a pause the name may only be mentioned ("CoCall is great"):
`perhaps_addressed` finds such sentences for `voice.addressing` to judge.
"""

import itertools
import unicodedata
from dataclasses import dataclass

from app.transcript.agent_name import NAME_WORDS, SENTENCE_ENDS, is_agent_name, normalised

_CLOSING = frozenset({"Pe", "Pf", "Po"})


_GREETINGS = frozenset(
    normalised(word)
    for word in {
        # Latin
        "hey", "heyy", "hi", "hii", "ok", "okay", "okey", "arre", "arey", "arrey", "aree",
        # Devanagari
        "हे", "हेय", "हाय", "ओके", "ओकेय", "अरे",
        # Bengali
        "হেই", "হে", "হাই", "ওকে", "আরে",
        # Tamil
        "ஹே", "ஹாய்", "ஓகே",
        # Telugu
        "హే", "హాయ్", "ఓకే", "అరే",
        # Kannada
        "ಹೇ", "ಹಾಯ್", "ಓಕೆ", "ಅರೆ",
        # Malayalam
        "ഹേ", "ഹായ്", "ഓക്കേ", "ഓകെ",
        # Gujarati
        "હે", "હેય", "હાય", "ઓકે", "અરે",
        # Gurmukhi
        "ਹੇ", "ਹਾਏ", "ਹਾਇ", "ਓਕੇ", "ਅਰੇ",
        # Odia
        "ହେ", "ହାଏ", "ଓକେ", "ଆରେ",
    }
)  # fmt: skip


_CLIPPED_NAMES = frozenset(
    normalised(word) for word in ("call", "कॉल", "કૉલ", "કોલ", "কল", "ਕਾਲ", "கால்", "కాల్", "ಕಾಲ್")
)
"""The name with its first syllable lost, as it can be when it opens what someone says."""


@dataclass(frozen=True, slots=True)
class PerhapsAddressed:
    """A sentence that opens with the name, but may only be about the Agent."""

    name: str
    """The name as written, with what separates it from the rest."""
    question: str
    """What is asked, if it speaks to the Agent."""


@dataclass(frozen=True, slots=True)
class _Word:
    text: str
    """Normalised: NFC, case-folded, zero-width characters dropped."""
    start: int
    end: int


def addressed(text: str, *, mid_sentence: bool = False) -> str | None:
    """What is asked after the Wake Phrase if `text` opens a sentence with it ("" if nothing yet),
    or None if it doesn't. `mid_sentence`: `text` continues a sentence, so only later sentences
    count. Every script is tried, as Saaras writes loanwords and names in any.
    """
    for start in _sentence_starts(text, skip_first=mid_sentence):
        question = _addressed_at(text, start)
        if question is not None:
            return question
    return None


def perhaps_addressed(
    text: str, *, mid_sentence: bool = False, opens_utterance: bool = True
) -> PerhapsAddressed | None:
    """The first sentence of `text` to open with the name and go straight on, if `addressed`
    finds none. `opens_utterance`: `text` begins what someone says, so its first word may have
    lost its first syllable ("कॉल, कैसे हो तुम?")."""
    for start in _sentence_starts(text, skip_first=mid_sentence):
        words = _words(text, start, limit=NAME_WORDS)
        end = _name_end(words)
        if end is None and start == 0 and opens_utterance and words:
            end = words[0].end if words[0].text in _CLIPPED_NAMES else None
        if end is None:
            continue
        question = "".join(itertools.dropwhile(_separates, text[end:])).strip()
        if question:
            name = text[words[0].start : len(text.rstrip()) - len(question)]
            return PerhapsAddressed(name, question)
    return None


def ends_sentence(text: str) -> bool:
    """True if `text` ends a sentence (closing quotes and brackets aside), or is empty."""
    for char in reversed(text):
        if char in SENTENCE_ENDS:
            return True
        if not (char.isspace() or unicodedata.category(char) in _CLOSING):
            return False
    return True


def _sentence_starts(text: str, *, skip_first: bool) -> list[int]:
    starts = [] if skip_first else [0]
    return starts + [i + 1 for i, char in enumerate(text) if char in SENTENCE_ENDS]


def _addressed_at(text: str, start: int) -> str | None:
    words = _words(text, start, limit=1 + NAME_WORDS)
    if not words:
        return None
    greeted = words[0].text in _GREETINGS
    name_end = _name_end(words[1:] if greeted else words)
    if name_end is None:
        return None
    rest = text[name_end:]
    if not greeted and not _paused_after_name(rest):
        return None
    return "".join(itertools.dropwhile(_separates, rest)).strip()


def _name_end(words: list[_Word]) -> int | None:
    """Where the name ends if `words` start with it; the longer reading first."""
    for count in range(min(NAME_WORDS, len(words)), 0, -1):
        if is_agent_name("".join(w.text for w in words[:count])):
            return words[count - 1].end
    return None


def _paused_after_name(rest: str) -> bool:
    """A bare name only calls the Agent if a pause (the text ends) or punctuation follows."""
    stripped = rest.lstrip()
    return not stripped or _is_punctuation(stripped[0])


def _words(text: str, start: int, *, limit: int) -> list[_Word]:
    """The first `limit` words from `start` within its sentence; hyphens separate words."""
    words: list[_Word] = []
    i = start
    while i < len(text) and len(words) < limit:
        if text[i] in SENTENCE_ENDS:
            break
        if _separates(text[i]):
            i += 1
            continue
        end = i
        while end < len(text) and not _separates(text[end]):
            end += 1
        words.append(_Word(normalised(text[i:end]), i, end))
        i = end
    return words


def _separates(char: str) -> bool:
    return char.isspace() or _is_punctuation(char)


def _is_punctuation(char: str) -> bool:
    return unicodedata.category(char).startswith("P")
