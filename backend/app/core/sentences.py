"""Where sentences end in text written a piece at a time, for whoever screens or speaks it."""

import re

_END = re.compile(r"(?<=[.?!।॥…])[\"'\u201d\u2019)\]]*\s+|\n+")
_ABBREVIATIONS = frozenset(
    {
        "mr", "mrs", "ms", "dr", "rs", "vs", "etc", "eg", "ie", "approx", "inc", "ltd", "st",
        "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    }
)  # fmt: skip


def cut(text: str) -> tuple[list[str], str]:
    """The whole sentences of `text`, each with the space after it, and what follows the last
    one, which may still be growing: joined, they are `text` again."""
    whole: list[str] = []
    start = 0
    for end in _END.finditer(text):
        if "\n" not in end.group() and _runs_on(text[start : end.start()], text[end.end() :][:1]):
            continue
        whole.append(text[start : end.end()])
        start = end.end()
    return whole, text[start:]


def _runs_on(text: str, then: str) -> bool:
    """ "Rs." or "e.g." doesn't end a sentence, nor does a lone initial ("A. Kumar"), nor "No."
    before a number. `then` is the next character, "" if it isn't written yet."""
    if not text.endswith("."):
        return False
    words = text[:-1].split()
    if not words:
        return False
    word = words[-1].casefold().replace(".", "")
    if word == "no":
        return not then or then.isdigit()
    return word in _ABBREVIATIONS or (len(word) == 1 and word.isalpha())
