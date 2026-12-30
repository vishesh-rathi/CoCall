"""What the Agent calls someone aloud, so that several people asking at once can tell whose answer
is whose.

A display name is whatever a guest typed, and the Agent says it in the host's name to the whole
call: only one or two plain words of it are ever said, and nothing of what names a device or a
room.
"""

import unicodedata
from collections.abc import Iterable

_MAX_WORD = 20
_JOINERS = "'\N{RIGHT SINGLE QUOTATION MARK}-"
_TITLES = frozenset({"dr", "mr", "mrs", "ms", "miss", "prof", "shri", "smt", "ca", "er", "adv"})
_NOT_PEOPLE = frozenset(
    {"admin", "android", "anonymous", "board", "boardroom", "caller", "cocall", "conference"}
    | {"desktop", "device", "galaxy", "guest", "host", "ipad", "iphone", "laptop", "macbook"}
    | {"meeting", "mobile", "office", "participant", "phone", "room", "speaker", "team"}
    | {"unknown", "user", "zoom"}
)


def spoken_name(name: str, others: Iterable[str] = ()) -> str | None:
    """Their first name, and the next word of it too if someone in `others` shares the first;
    None if the display name doesn't read as a person's."""
    words = _name_words(name)
    if not words:
        return None
    first = words[0]
    shared = any(theirs and theirs[0] == first for theirs in map(_name_words, others))
    return " ".join(words[:2]) if shared else first


def _name_words(name: str) -> list[str]:
    """The words of the name before any "(Acme)", "| Acme" or "- Acme", without titles and
    initials; none if any of them isn't a person's."""
    kept: list[str] = []
    for word in name.replace("(", " | ").replace(",", " | ").split():
        if not any(map(_is_letter, word)):
            break
        plain = word.strip(".")
        spellable = all(_is_letter(char) or char in _JOINERS for char in plain)
        if len(plain) > _MAX_WORD or not spellable:
            return []
        if plain.casefold() in _NOT_PEOPLE:
            return []
        if len(plain) > 1 and plain.casefold() not in _TITLES:
            kept.append(plain.capitalize() if plain.isupper() or plain.islower() else plain)
    return kept


def _is_letter(char: str) -> bool:
    """A letter, or a vowel sign of an Indian script."""
    return unicodedata.category(char)[0] in "LM"
