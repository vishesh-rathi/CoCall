"""Hindi heard as English: Saaras's language detection often tags Hindi or Hinglish said in a
call as English (`en-IN`) and writes it in Latin letters ("Kya tum Hindi mein baat kar sakte
ho?"). Left so, the Transcript shows Hindi under an English tag and the Agent answers a Hindi
question in English. A sentence in Latin script built on Hindi's everyday words is Hindi, so it
is tagged `hi-IN`; the native text is then written in Devanagari (`code_mixing`).
"""

import re

from app.transcript.model import language_tag

HINDI = "hi-IN"

_MARKERS = frozenset(
    {
        "kya", "kyaa", "kaise", "kaisa", "kaisi", "kaun", "kab", "kahan", "kahaan", "kyun", "kyon",
        "kyu", "kitna", "kitne", "kitni", "hai", "hain", "hoon", "hun", "hu", "ho", "hota", "hoti",
        "hote", "hoga", "hogi", "honge", "tha", "thi", "thhe", "raha", "rahe", "rahi", "tum",
        "tumhe", "tumko", "tumhara", "tumhari", "aap", "aapka", "aapki", "aapke", "aapko", "mujhe",
        "mujhko", "mera", "meri", "mere", "hum", "hamara", "hamari", "hamare", "humko", "hamein",
        "unka", "unki", "unke", "unko", "inka", "inki", "uska", "uski", "uske", "yeh", "woh", "vo",
        "wo", "voh", "ye", "mein", "mai", "ka", "ki", "ke", "ko", "se", "ne", "aur", "lekin",
        "magar", "par", "pe", "bhi", "toh", "nahi", "nahin", "mat", "haan", "ji", "kar", "karo",
        "karna", "karne", "karte", "karta", "karti", "kariye", "kijiye", "karenge", "kiya", "kiye",
        "sakte", "sakta", "sakti", "sakenge", "chahiye", "chahte", "chahta", "chahti", "batao",
        "bataiye", "bataye", "bolo", "boliye", "dekho", "dekhiye", "suno", "suniye", "chalo",
        "samjhe", "samjha", "samajh", "pata", "baat", "baare", "liye", "wala", "wali", "wale",
        "abhi", "accha", "acha", "achha", "theek", "thik", "bahut", "kuch", "kuchh", "sab",
        "sabhi", "zaroor", "zarur", "matlab", "yaar",
    }
)  # fmt: skip
"""Hindi's commonest function words and verbs as typed in Latin letters, left out where they
are also common English words ("main", "to", "do", "hi", "me", "us", "is", "tab")."""
_MIN_MARKERS = 2
_MIN_SHARE = 0.3
_WORD = re.compile(r"[a-z]+")


def romanised_hindi(text: str) -> bool:
    """Whether `text`, in Latin letters, is Hindi or Hinglish rather than English."""
    words = _WORD.findall(text.casefold())
    markers = sum(word in _MARKERS for word in words)
    return markers >= _MIN_MARKERS and markers >= _MIN_SHARE * len(words)


def heard_language(text: str, language: str | None) -> str | None:
    """The language `text` was said in: Saaras's tag, unless it says English (or nothing) for
    romanised Hindi."""
    tag = language_tag(language)
    if (tag is None or tag.lower().startswith("en")) and romanised_hindi(text):
        return HINDI
    return tag
