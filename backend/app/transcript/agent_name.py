"""The Agent's name, "CoCall", as Sarvam writes it in any script, and the name Saaras adds that
nobody said.

"CoCall" is always one of a meeting's keyterms so the Wake Phrase is heard; the bias also makes
Saaras write the name, alone, on the quiet tail of an Utterance ("…राय दे सकते हो? को कॉल।")
when nobody said it. `without_phantom_name` drops such a bare name from the Transcript, and the
voice listener ignores it the same way before looking for the Wake Phrase, so it wakes nothing.
"""

import unicodedata

_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
"""Zero-width joiners Indic text carries inconsistently."""


def normalised(word: str) -> str:
    return unicodedata.normalize("NFC", word).casefold().translate(_INVISIBLE)


_NAMES = frozenset(
    normalised(name)
    for name in {
        # Latin
        "cocall", "kocall", "kokol", "kokal",
        # Devanagari ("कोकल" is one edit away; listing it would let "लोकल" in)
        "कोकॉल", "कोकोल", "कोकाल",
        # Bengali
        "কোকল", "কোকোল",
        # Tamil
        "கோகால்", "கோகோல்",
        # Telugu
        "కోకాల్", "కోకోల్",
        # Kannada
        "ಕೋಕಾಲ್", "ಕೋಕೋಲ್",
        # Malayalam
        "കോകോൾ", "കോക്കോൾ", "കോകാൾ",
        # Gujarati
        "કોકૉલ", "કોકોલ", "કોકાલ",
        # Gurmukhi
        "ਕੋਕਾਲ", "ਕੋਕੋਲ",
        # Odia
        "କୋକଲ", "କୋକାଲ", "କୋକୋଲ",
    }
)  # fmt: skip
"""Renderings of "CoCall" without spaces; best guesses until collected from real recordings."""


def is_agent_name(word: str) -> bool:
    """Whether `word` (normalised, spaces dropped) is the Agent's name, or one edit from a
    rendering of it starting with the same letter."""
    return any(_one_edit_from(word, name) for name in _NAMES)


def _one_edit_from(word: str, name: str) -> bool:
    if not word or word[0] != name[0]:
        return False
    at = 0
    while at < min(len(word), len(name)) and word[at] == name[at]:
        at += 1
    # From where they part, they are alike again after one letter changed, missing or added.
    word_rest, name_rest = word[at:], name[at:]
    return (
        word_rest[1:] == name_rest[1:] or word_rest == name_rest[1:] or word_rest[1:] == name_rest
    )


SENTENCE_ENDS = frozenset(".?!।॥…")
NAME_WORDS = 2
"""The name may be written as one word or two ("co call", "को कॉल")."""


def bare_name(text: str) -> bool:
    """Whether `text` is only the Agent's name, with punctuation: "CoCall.", "को कॉल।"."""
    words = "".join(
        c if c.isalnum() or unicodedata.category(c).startswith("M") else " " for c in text
    ).split()
    return 0 < len(words) <= NAME_WORDS and is_agent_name(normalised("".join(words)))


def without_phantom_name(text: str) -> str:
    """`text` without a closing sentence that is only the Agent's name, when other sentences come
    before it. A name said as part of a sentence ("Thanks, CoCall.") or alone stays."""
    while True:
        body = text.rstrip()
        ends = [i for i, c in enumerate(body[:-1]) if c in SENTENCE_ENDS]
        if not ends:
            return text
        before, last = body[: ends[-1] + 1], body[ends[-1] + 1 :]
        if not before.strip() or not bare_name(last):
            return text
        text = before
