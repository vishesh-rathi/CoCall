"""Whether a cleaned text still says what was said: cleaning only removes words (fillers, false
starts, repetitions) and writes numbers in digits, so anything else is a rewrite.

The model is fed what people said, so a spoken instruction could get an Utterance rewritten
("agreed" to "not agreed") in the export (security review F12). Numbers are checked in
`export.numbers`; this checks the words, in any script:
- **nothing added, moved or doubled** but AM or PM: every other word must come from what was
  said, in the order said;
- **no negation added or lost** ("not", "नहीं", "nahi", "இல்லை"...), however it is spelled in
  the languages CoCall transcribes, so dropping a "not" is caught though it is only a removal;
  only a repeated one the Utterance opens with and turns away from ("no no no, that's fine")
  may go;
- **most of it kept**: at least half of the words that aren't fillers, so a clause can't go;
  a number newly in digits stands for a few words said ("half past three in the afternoon").

Words containing a digit are the numbers' business, not this module's. A negation fused into a
verb (Tamil, Telugu, Kannada and Malayalam often do it) is out of reach, which the first rule
covers when the model would have to write a new word to flip it.
"""

import unicodedata

_ADDABLE = frozenset({"am", "pm", "a.m", "p.m"})
"""Words the standard form of a time may add ("3:30 PM" for "साढ़े तीन बजे शाम")."""

_NEGATIONS = frozenset(
    {
        # English; contractions ending in n't count as "not".
        "not", "no", "never", "nothing", "none", "nobody", "nowhere", "neither", "nor",
        "cannot", "without",
        # Hindi, Hinglish ("ना", "na" left out: mostly the tag of "hai na?", a filler)
        "नहीं", "नही", "न", "मत", "nahi", "nahin", "nai", "mat",
        # Marathi
        "नाही", "नको", "nako",
        # Gujarati
        "નથી", "નહીં", "નહિ", "ના", "ન", "nathi",
        # Bengali
        "না", "নয়", "নেই", "নি", "nei", "noy",
        # Punjabi
        "ਨਹੀਂ", "ਨਾ",
        # Odia
        "ନାହିଁ", "ନା",
        # Tamil
        "இல்லை", "இல்ல", "வேண்டாம்", "illa", "illai", "vendam",
        # Telugu
        "కాదు", "లేదు", "వద్దు", "kaadu", "ledu", "vaddu",
        # Kannada
        "ಇಲ್ಲ", "ಅಲ್ಲ", "ಬೇಡ", "alla", "beda",
        # Malayalam
        "ഇല്ല", "അല്ല", "വേണ്ട", "venda",
    }
)  # fmt: skip

_FILLERS = frozenset(
    {
        "um", "umm", "uh", "uhh", "hmm", "er", "ah", "oh", "like", "you", "know", "i", "mean",
        "so", "well", "basically", "actually", "okay", "ok", "right", "yeah",
        "matlab", "toh", "to", "haan", "han", "accha", "achha", "acha", "yaani", "na",
        "उम", "अं", "मतलब", "हाँ", "हां", "अच्छा", "तो", "यानी", "ना",
    }
)  # fmt: skip
"""Not counted in what must be kept: removing them is what cleaning is for."""

_KEPT_SHARE = 0.5
_KEPT_CHECKED_FROM = 4
"""Words, beyond fillers, an Utterance needs before the share kept is checked."""
_WORDS_PER_NUMBER = 5
"""Words said that a number written in digits may replace ("twelve hundred rupees")."""


def keeps_meaning(said: str, cleaned: str) -> bool:
    """Whether `cleaned` only removes words from `said`, keeps its negations and most of it."""
    said_words, cleaned_words = _words(said), _words(cleaned)
    new_numbers = set(_numbers(cleaned)) - set(_numbers(said))
    if not _in_order([w for w in cleaned_words if w not in _ADDABLE], said_words):
        return False
    negated, kept = _negations(said_words), _negations(cleaned_words)
    if not kept <= negated or not negated - kept <= _opening_no(said):
        return False
    content = {word for word in said_words if word not in _FILLERS}
    lost = len(content - set(cleaned_words)) - _WORDS_PER_NUMBER * len(new_numbers)
    if len(content) < _KEPT_CHECKED_FROM:
        return True
    return lost <= (1 - _KEPT_SHARE) * len(content)


def _in_order(words: list[str], said: list[str]) -> bool:
    """Whether `words` are `said` with some left out."""
    left = iter(said)
    return all(word in left for word in words)


def _opening_no(text: str) -> set[str]:
    """The "no" of an opening "no no no," said to start over: repeated, set off from what follows
    by punctuation or a filler ("nahi nahi karenge" isn't), and not said again."""
    chunks = text.casefold().split()
    words = [_word(chunk) for chunk in chunks]
    start = next((n for n, word in enumerate(words) if word not in _FILLERS), len(words))
    end = start
    while end < len(words) and words[end] == words[start] and words[start] in _NEGATIONS:
        end += 1
    if end - start < 2 or end == len(words) or words[start] in words[end:]:
        return set()
    set_off = _is_punctuation(chunks[end - 1][-1]) or words[end] in _FILLERS
    return {words[start]} if set_off else set()


def _words(text: str) -> list[str]:
    """Words as written, casefolded, without the punctuation around them (a curly apostrophe
    made straight); numbers left out."""
    return [word for word in _tokens(text) if not _has_digit(word)]


def _numbers(text: str) -> list[str]:
    return [word for word in _tokens(text) if _has_digit(word)]


def _tokens(text: str) -> list[str]:
    return [token for chunk in text.casefold().split() if (token := _word(chunk))]


def _word(chunk: str) -> str:
    """One spelling for each word: letters with a nukta are encoded in two ways, and a stutter
    ("i-i", "th-the") is the word it comes to."""
    word = _stripped(unicodedata.normalize("NFC", chunk).replace("\u2019", "'"))
    *starts, whole = word.split("-")
    return whole if starts and all(s and whole.startswith(s) for s in starts) else word


def _has_digit(word: str) -> bool:
    return any(character.isdigit() for character in word)


def _stripped(chunk: str) -> str:
    start, end = 0, len(chunk)
    while start < end and _is_punctuation(chunk[start]):
        start += 1
    while end > start and _is_punctuation(chunk[end - 1]):
        end -= 1
    return chunk[start:end]


def _is_punctuation(character: str) -> bool:
    return unicodedata.category(character)[0] in "PS"


def _negations(words: list[str]) -> set[str]:
    return {
        "not" if word.endswith("n't") else word
        for word in words
        if word in _NEGATIONS or word.endswith("n't")
    }
