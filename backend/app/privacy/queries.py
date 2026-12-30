"""Whether a web search query may leave CoCall (ADR 0016, security review F12): the one check every
query passes, from an answer's lookup or from the Verifier's web Finding (ADR 0012)."""

import re
from collections.abc import Iterable
from datetime import datetime

from app.core.figures import amounts, figures
from app.core.ist import IST
from app.privacy.policy import Destination
from app.privacy.redaction import may_go

MAX_QUERY_WORDS = 14

_WORD = re.compile(r"\w+")
_PUBLIC_WORDS = frozenset(
    re.findall(
        r"\w+",
        "january february march april may june july august september october november december "
        "jan feb mar apr jun jul aug sep sept oct nov dec "
        "monday tuesday wednesday thursday friday saturday sunday "
        "india indian usa uae singapore europe european america american britain british "
        "rbi sebi irdai npci uidai gst gstin tds cbic cbdt mca sec fda imf ecb",
    )
)
"""Capitalised words that name nobody's client or project: months, weekdays, large markets, and
the regulators and taxes a public fact is looked up by. A closed set: anything else stays a
name."""
_YEARS_BACK = 15
_YEARS_AHEAD = 5
"""A year this near today dates a public fact ("repo rate 2026"); the call saying it too makes
it nobody's figure."""
_SENTENCE_STARTS = frozenset(".!?:;,•·|\"'([-\n\u2013\u2014")  # with en and em dashes
"""What may come before a word capitalised only for opening a sentence, line, bullet or cell
(a sheet's text is CSV, so a header's "Price" is no name)."""


def private_safe_query(
    query: str,
    *,
    question: str,
    names: Iterable[str],
    private: Iterable[str],
    materials: Iterable[str] = (),
) -> str | None:
    """`query`, tidied, if it may go to a search engine, else None: at most `MAX_QUERY_WORDS`
    words, no identifier or credential (`may_go`), no word of anyone's name in
    `names`, no figure found in `private` (the Transcript and passages the model saw) but a
    plain recent year, and no proper noun of the Materials' passages in `materials` (a client, a
    codename) but `_PUBLIC_WORDS`, unless the asker said it in `question` themselves (security
    review F12)."""
    query = " ".join(query.split()).strip(" \"'")
    if not query or len(query.split()) > MAX_QUERY_WORDS:
        return None
    if not may_go(query, Destination.WEB_SEARCH):
        return None
    words = {word.casefold() for word in _WORD.findall(query)}
    for name in names:
        if any(len(part) > 2 and part.casefold() in words for part in _WORD.findall(name)):
            return None
    leaked = figures(query) - figures(question) - _years(query)
    if leaked and any(leaked & figures(text) for text in private):
        return None
    asked = {word.casefold() for word in _WORD.findall(question)}
    if (words - asked - _PUBLIC_WORDS) & proper_nouns(materials):
        return None
    return query


def _years(query: str) -> set[str]:
    """The recent years `query` names, none that is an amount in it ("₹2026", "2026 lakh")."""
    this_year = datetime.now(IST).year
    recent = {str(year) for year in range(this_year - _YEARS_BACK, this_year + _YEARS_AHEAD + 1)}
    found = list(amounts(query))
    counted = {a.number for a in found if a.money or a.scale or a.percent}
    return {a.number for a in found if a.written in recent} - counted


def proper_nouns(texts: Iterable[str]) -> set[str]:
    """Words, casefolded, that `texts` only ever write capitalised, at least once inside a
    sentence: "Zephyr" in "the Zephyr rollout", not "Pricing" heading a sheet that also says
    "pricing". Words of three letters or more; digits aren't words here."""
    capitalised: set[str] = set()
    mid_sentence: set[str] = set()
    lowercase: set[str] = set()
    for text in texts:
        for match in _WORD.finditer(text):
            word = match.group()
            if len(word) < 3 or not word.isalpha():
                continue
            folded = word.casefold()
            if not word[0].isupper():
                lowercase.add(folded)
                continue
            capitalised.add(folded)
            if not _opens_sentence(text, match.start()):
                mid_sentence.add(folded)
    return (capitalised & mid_sentence) - lowercase


def _opens_sentence(text: str, start: int) -> bool:
    before = start - 1
    while before >= 0 and text[before] in " \t\r\f\v":
        before -= 1
    return before < 0 or text[before] in _SENTENCE_STARTS
