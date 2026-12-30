"""Finding personal identifiers and credentials in text (ADR 0017), with Microsoft Presidio.

Presidio's own recognizers find the identifiers: phone numbers (python-phonenumbers), emails,
card numbers (Luhn), IBANs, crypto wallets, US SSNs, and India's Aadhaar (Verhoeff), PAN,
passport and voter ids. CoCall adds Indian bank account numbers and UPI ids, and credentials:
detect-secrets' maintained vendor detectors (AWS, GitHub, Slack, Stripe, OpenAI and others), plus
whole JWTs, PEM private-key blocks, `sk-`/`AIza` keys and "password: …" assignments.

Names, companies, places, dates and amounts are never detected: answers, Claims and the amount
guardrails are about exactly them. So no NER model is loaded; context words ("account number",
"aadhaar") are matched on a blank spaCy tokenizer, which keeps detection to regular expressions
and checksums (milliseconds, no model download) and works the same on Hindi and Hinglish text.
"""

import bisect
import hashlib
import ipaddress
import math
import re
import threading
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from typing import cast, override

import phonenumbers
import spacy
from detect_secrets.core.plugins.util import get_mapping_from_secret_type_to_class
from detect_secrets.plugins.base import RegexBasedDetector
from detect_secrets.plugins.keyword import KeywordDetector
from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
    RecognizerResult,
)
from presidio_analyzer.context_aware_enhancers import LemmaContextAwareEnhancer
from presidio_analyzer.nlp_engine import NlpArtifacts, NlpEngine
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer,
    CryptoRecognizer,
    EmailRecognizer,
    IbanRecognizer,
    InAadhaarRecognizer,
    InPanRecognizer,
    InPassportRecognizer,
    InVoterRecognizer,
    PhoneRecognizer,
    UsSsnRecognizer,
)
from spacy.tokens import Doc

from app.core.currencies import CURRENCY, MONEY_WORD
from app.privacy.normalising import normalised

_LANGUAGE = "en"
"""Presidio's language tag for every recognizer. The patterns don't depend on the script, so
Hindi and Hinglish text is analysed as "en" too."""
SCORE_THRESHOLD = 0.4
"""Presidio's confidence below which a match is ignored. Checksummed and vendor-specific matches
score far above it; weak patterns (a 9-18 digit number, a passport-like code) reach it only with
a context word near them ("account number", "passport")."""
_PHONE_REGIONS = ("IN", "US", "GB", "AE", "AU", "CA")
"""Where a number written without a country code may be from wherever it stands: India and the
places its clients most often call from. Any number with a country code (+65 …) is found
whatever its region."""
_PHONE_REGIONS_NEAR_A_WORD = (
    *("SG", "SA", "QA", "KW", "BH", "OM", "JO", "LB", "IQ", "IR", "IL", "TR", "EG"),
    *("IE", "FR", "DE", "IT", "ES", "PT", "NL", "BE", "LU", "CH", "AT", "SE", "NO", "DK"),
    *("FI", "IS", "PL", "CZ", "SK", "HU", "RO", "BG", "GR", "HR", "RS", "SI", "EE", "LV"),
    *("LT", "UA", "RU", "BY", "KZ", "UZ"),
    *("JP", "KR", "CN", "HK", "TW", "MO", "MY", "TH", "VN", "PH", "ID", "NZ"),
    *("PK", "BD", "LK", "NP", "MM", "KH"),
    *("MA", "DZ", "TN", "LY", "ZA", "NG", "KE", "GH", "ET", "TZ", "UG", "RW", "SN", "CI"),
    *("CM", "ZW", "ZM", "AO", "MZ"),
    *("MX", "BR", "AR", "CL", "CO", "PE", "VE", "EC", "UY", "PY", "BO"),
    *("CR", "PA", "GT", "DO", "CU", "JM", "TT"),
)
"""The world's other larger and nearer countries. Together their local formats take most
7-10 digit numbers (seven in ten order and invoice numbers read as one of them), so their
numbers without a country code are found only just after a word for a phone."""
_PHONE_WORD = re.compile(
    r"(?<![^\W\d_])(?:call(?:ed|ing)?|phones?|mobiles?|mob|cell|whatsapp|telephone|tel|ph"
    r"|contact|dial|ring|reach|फ़ोन|फोन|मोबाइल|कॉल)(?![^\W\d_])",
    re.IGNORECASE,
)
"""Not "number": "order number" and "invoice number" come before the numbers this would find."""
_PHONE_WORD_REACH = 40
"""How many characters before a number a word for a phone is looked for: "call me on", "her
WhatsApp is"."""
_SENTENCE_END = re.compile(r"[.;!?।](?:\s|$)")


class Kind(StrEnum):
    """What was found. A credential is never given back to anyone, even restored from a
    placeholder (`privacy.Redaction`); every other kind is."""

    PHONE = "PHONE"
    EMAIL = "EMAIL"
    CARD = "CARD"
    BANK_ACCOUNT = "BANK_ACCOUNT"
    UPI = "UPI"
    IBAN = "IBAN"
    CRYPTO = "CRYPTO_WALLET"
    AADHAAR = "AADHAAR"
    PAN = "PAN"
    PASSPORT = "PASSPORT"
    VOTER_ID = "VOTER_ID"
    SSN = "SSN"
    GSTIN = "GSTIN"
    """Only a sole proprietor's, which carries the person's PAN; a company's is on its invoices."""
    DRIVING_LICENCE = "DRIVING_LICENCE"
    DATE_OF_BIRTH = "DATE_OF_BIRTH"
    IP_ADDRESS = "IP_ADDRESS"
    CREDENTIAL = "CREDENTIAL"


_ENTITY_KINDS = {
    "PHONE_NUMBER": Kind.PHONE,
    "EMAIL_ADDRESS": Kind.EMAIL,
    "CREDIT_CARD": Kind.CARD,
    "IN_BANK_ACCOUNT": Kind.BANK_ACCOUNT,
    "IN_UPI": Kind.UPI,
    "IBAN_CODE": Kind.IBAN,
    "CRYPTO": Kind.CRYPTO,
    "IN_AADHAAR": Kind.AADHAAR,
    "IN_PAN": Kind.PAN,
    "IN_PASSPORT": Kind.PASSPORT,
    "IN_VOTER": Kind.VOTER_ID,
    "US_SSN": Kind.SSN,
    "IN_GSTIN": Kind.GSTIN,
    "IN_DRIVING_LICENCE": Kind.DRIVING_LICENCE,
    "DATE_OF_BIRTH": Kind.DATE_OF_BIRTH,
    "IP_ADDRESS": Kind.IP_ADDRESS,
    "CREDENTIAL": Kind.CREDENTIAL,
}


@dataclass(frozen=True, slots=True)
class Found:
    """`text[start:end]` is an identifier or a credential of `kind`."""

    kind: Kind
    start: int
    end: int


class _Keywords(list[str]):
    """A text's keywords, still a list, but asked about in constant time: the context enhancer
    asks whether each word near every match is one, which over a plain list of all the text's
    keywords made a long text with many candidates (a sheet of 12-digit numbers) quadratic."""

    def __init__(self, keywords: Iterable[str]) -> None:
        super().__init__(keywords)
        self._set = frozenset(self)

    @override
    def __contains__(self, keyword: object) -> bool:
        return keyword in self._set


def _mark_ranges() -> str:
    """Every combining mark (Devanagari's vowel signs and viramas among them) as regex ranges:
    Python's \\w leaves them out, which would cut "जन्म" into "जन" and "म"."""
    ranges: list[str] = []
    start = None
    for code in range(0x300, 0x10000):
        mark = unicodedata.category(chr(code)).startswith("M")
        if mark and start is None:
            start = code
        if not mark and start is not None:
            ranges.append(f"\\u{start:04x}-\\u{code - 1:04x}")
            start = None
    return "".join(ranges)


_TOKEN = re.compile(rf"(?:[^\W_]|[{_mark_ranges()}])+|\S")
"""A word (letters, digits and their marks, in any script) or one other character."""


class _Tokens(NlpEngine):
    """A Presidio NLP engine that only tokenises, enough for context words, with no model to
    download or load. Lemmas are the lowercased tokens. A regular expression, not spaCy's
    tokenizer, which takes quadratic time over a long run of punctuation ("a:a:a:…")."""

    def __init__(self) -> None:
        self._vocab = spacy.blank(_LANGUAGE).vocab

    @override
    def load(self) -> None:
        pass

    @override
    def is_loaded(self) -> bool:
        return True

    @override
    def process_text(self, text: str, language: str) -> NlpArtifacts:
        tokens = list(_TOKEN.finditer(text))
        artifacts = NlpArtifacts(
            entities=[],
            tokens=cast(Doc, [token[0] for token in tokens]),
            tokens_indices=[token.start() for token in tokens],
            lemmas=[token[0].lower() for token in tokens],
            nlp_engine=self,
            language=language,
        )
        artifacts.keywords = _Keywords(artifacts.keywords)
        return artifacts

    @override
    def process_batch(
        self,
        texts: Iterable[str],
        language: str,
        batch_size: int = 1,
        n_process: int = 1,
        **kwargs: object,
    ) -> Iterator[tuple[str, NlpArtifacts]]:
        for text in texts:
            yield text, self.process_text(text, language)

    @override
    def is_stopword(self, word: str, language: str) -> bool:
        return self._vocab[word].is_stop

    @override
    def is_punct(self, word: str, language: str) -> bool:
        return bool(word) and all(not character.isalnum() for character in word)

    @override
    def get_supported_entities(self) -> list[str]:
        return []

    @override
    def get_supported_languages(self) -> list[str]:
        return [_LANGUAGE]


class _Context(LemmaContextAwareEnhancer):
    """Presidio's context enhancer, finding a match's token by bisection: its own linear scan
    makes a long text with many weak candidates (a sheet of 12-digit numbers) quadratic."""

    @staticmethod
    @override
    def _find_index_of_match_token(
        word: str, start: int, tokens: object, tokens_indices: list[int]
    ) -> int:
        if not tokens_indices:
            raise ValueError(f"No tokens to find {word!r} in")
        # The token starting at `start`, or else the one it falls inside.
        return max(0, bisect.bisect_right(tokens_indices, start) - 1)


_PHONE_LIKE = re.compile(r"[+(]?\d[\d \t().-]{5,22}\d")
_NOT_A_PHONE = re.compile(
    r"\d{1,2}[-./ ]\d{1,2}[-./ ]\d{2,4}"
    r"|\d{1,2}[-./]\d{1,2}[-./](?:19|20)\d\d \d{1,2}"
    r"|\d{4}[-./]\d{1,2}[-./]\d{1,2}(?: \d{1,2})?"
    r"|(?:19|20)\d\d(?:\s*[-/ ]\s*(?:19|20)\d\d)+"
    r"|(?:19|20)\d\d[-.][\d.-]+"
    r"|\d+\.\d+(?:\s+\d+\.\d+)+"
    r"|\d{1,3}(?:[ ,.]\d{3})*[ ,.]000|\d{1,4}00000"
)
"""Numbers some region's local phone format accepts that are a date, a span of years, a list
of decimals or a round amount instead ("31-05-2026", "2026-12-22 10:30", "2025-2026",
"36.6 37.2", "4 500 000")."""
_ROUND_RANGE = re.compile(r"(\d+00)\s*-\s*([1-9]\d*00)")


def _no_phone(number: str) -> bool:
    """Whether it is one of `_NOT_A_PHONE`, or a range of round figures ("3000-4000"). A range
    goes up: "98000-00000" and "98700-43200" are mobile numbers."""
    span = _ROUND_RANGE.fullmatch(number)
    if span is not None and int(span[1]) < int(span[2]):
        return True
    return _NOT_A_PHONE.fullmatch(number) is not None


_CURRENCY_BEFORE = re.compile(rf"{CURRENCY}\s?$", re.IGNORECASE)
_CURRENCY_AFTER = re.compile(rf"\s?{MONEY_WORD}", re.IGNORECASE)
_CURRENCY_REACH = 5
_PHONE_DIGITS = 7
"""Fewer digits than this is no phone number anywhere; most numbers said in a meeting (prices,
dates, times) are shorter, so they never reach python-phonenumbers."""


class _PhoneRecognizer(PhoneRecognizer):
    """Presidio's phone recognizer, run only on stretches that could be a phone number. Over a
    whole Transcript, python-phonenumbers otherwise weighs every number said, for each region."""

    @override
    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        results: list[RecognizerResult] = []
        for candidate in _PHONE_LIKE.finditer(text):
            if sum(character.isdigit() for character in candidate[0]) < _PHONE_DIGITS:
                continue
            for result in super().analyze(
                candidate[0], entities, cast(NlpArtifacts, nlp_artifacts)
            ):
                found = candidate[0][result.start : result.end]
                if not found.startswith("+") and _no_phone(found):
                    continue
                result.start += candidate.start()
                result.end += candidate.start()
                if not found.startswith("+") and (
                    _is_money(text, result.start, result.end)
                    or (_TWO_FIVES.fullmatch(found) and _follows_a_price_word(text, result.start))
                ):
                    continue
                results.append(result)
        return EntityRecognizer.remove_duplicates(results)


_TWO_FIVES = re.compile(r"[1-9]\d{4} [1-9]\d{4}")
_PRICE_WORD_BEFORE = re.compile(
    r"(?<![^\W_])(?:pric(?:e|es|ing)|plans?|rates?|costs?|fees?|mrp|quotes?|revenue"
    r"|basic|starter|standard|pro|premium|enterprise|कीमत|दाम|रेट)"
    r"(?:\s+(?:is|are|was|hai|hain|from|of|at|है|हैं))?\s*[:=|-]?\s*$",
    re.IGNORECASE,
)
_PRICE_WORD_REACH = 30


def _follows_a_price_word(text: str, start: int) -> bool:
    """Whether what stands at `start` comes straight after a word for a price or a plan ("Pro
    91499 95761"), in a sentence that mentions no phone."""
    before = text[max(0, start - _PRICE_WORD_REACH) : start]
    return bool(_PRICE_WORD_BEFORE.search(before)) and not _PHONE_WORD.search(
        text, max(0, start - _PHONE_WORD_REACH), start
    )


def _is_money(text: str, start: int, end: int) -> bool:
    """Whether a currency stands right before or after `text[start:end]`: "₹9876543210"."""
    before = text[max(0, start - _CURRENCY_REACH) : start]
    return bool(_CURRENCY_BEFORE.search(before) or _CURRENCY_AFTER.match(text, end))


class _PhoneNearAWordRecognizer(_PhoneRecognizer):
    """Phone numbers without a country code from `_PHONE_REGIONS_NEAR_A_WORD`, found only just
    after a word for a phone. Elsewhere python-phonenumbers is never asked: across that many
    regions it is slow as well as wrong."""

    @override
    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        results: list[RecognizerResult] = []
        for word in _PHONE_WORD.finditer(text):
            number = _first_number_after(text, word.end())
            if number is None:
                continue
            regions = tuple(
                region for region in _PHONE_REGIONS_NEAR_A_WORD if _valid_in(number[0], region)
            )
            if not regions:
                continue
            phones = _phones_from(regions).analyze(number[0], entities, nlp_artifacts)
            for result in phones:
                # Presidio drops a result whose recognizer it doesn't know.
                result.recognition_metadata = {
                    RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                    RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                }
                result.start += number.start()
                result.end += number.start()
                results.append(result)
        return EntityRecognizer.remove_duplicates(results)


def _valid_in(number: str, region: str) -> bool:
    """A tenth of what python-phonenumbers' matcher costs, which accepts only a valid number."""
    try:
        return phonenumbers.is_valid_number(phonenumbers.parse(number, region))
    except phonenumbers.NumberParseException:
        return False


@cache
def _phones_from(regions: tuple[str, ...]) -> _PhoneRecognizer:
    return _PhoneRecognizer(supported_regions=regions)


def _first_number_after(text: str, start: int) -> re.Match[str] | None:
    """The number a word for a phone at `start` is about: the first long enough, in its
    sentence and within reach ("the phone budget is 4 500 000; order 45678912" is about the
    amount, not the order)."""
    for within in _PHONE_LIKE.finditer(text, start, start + _PHONE_WORD_REACH):
        if _SENTENCE_END.search(text, start, within.start()):
            return None
        # Matched again without the reach's end, which may cut through it.
        candidate = cast(re.Match[str], _PHONE_LIKE.match(text, within.start()))
        if sum(character.isdigit() for character in candidate[0]) >= _PHONE_DIGITS:
            return candidate
    return None


_YEARS = re.compile(r"(?:20\d\d[ -]){2}20\d\d")


def is_years(text: str) -> bool:
    """Whether `text` is three years in a row, a common table heading. One in ten passes the
    Aadhaar checksum."""
    return _YEARS.fullmatch(text) is not None


_THREE_PRICES = re.compile(r"\d{3}[059] \d{3}[059] \d{3}[059]")


def are_prices(text: str, start: int, end: int) -> bool:
    """Whether `text[start:end]` is three four-digit prices side by side after a word for one
    ("Pro 2199 5899 9899"), not an Aadhaar number. One in ten passes its checksum too."""
    return bool(_THREE_PRICES.fullmatch(text, start, end)) and _follows_a_price_word(text, start)


class _AadhaarRecognizer(InAadhaarRecognizer):
    @override
    def analyze(
        self,
        text: str,
        entities: list[str],
        nlp_artifacts: NlpArtifacts | None = None,
        regex_flags: int | None = None,
    ) -> list[RecognizerResult]:
        found = super().analyze(text, entities, nlp_artifacts, regex_flags)
        return [result for result in found if not are_prices(text, result.start, result.end)]

    @override
    def validate_result(self, pattern_text: str) -> bool:
        return not is_years(pattern_text) and super().validate_result(pattern_text)


_PAN_PATTERNS = [pattern for pattern in InPanRecognizer.PATTERNS if pattern.score >= 0.1]
"""Presidio's PAN patterns but its "Low" one, which looks ahead across the whole line and so
matches any 10-letter word on a line that has a year in it."""

_SPELT_PAN = Pattern(
    "PAN spelt out",
    # Presidio matches with the `regex` module, which allows this lookbehind.
    r"(?<=\b(?i:pan)(?:\s+(?i:card|number|no\.?)){0,2}(?:\s*[:-]|\s+(?i:is|hai))?\s{0,3})"
    r"(?-i:(?!INDIA)[A-Z](?:[ -]?[A-Z]){4}[ -]?\d(?:[ -]?\d){3}[ -]?[A-Z])\b",
    0.6,
)
"""A PAN in groups or letter by letter, after the word: "PAN ABCPE 1234 F", "A B C D E 1 2 3
4 F". Capitals only, as "pan India 2026 a" is prose."""


_ACCOUNT_AMOUNT = re.compile(r"\d+0{5}")


class _BankAccountRecognizer(PatternRecognizer):
    """9 to 18 digits near a word for an account, but an amount that happens to be: "the account
    did 125000000 last year"."""

    @override
    def analyze(
        self,
        text: str,
        entities: list[str],
        nlp_artifacts: NlpArtifacts | None = None,
        regex_flags: int | None = None,
    ) -> list[RecognizerResult]:
        return [
            result
            for result in super().analyze(text, entities, nlp_artifacts, regex_flags)
            if _NUMBER_LABEL_BEFORE.search(text, max(0, result.start - 20), result.start)
            or not (
                _ACCOUNT_AMOUNT.fullmatch(text, result.start, result.end)
                or _is_money(text, result.start, result.end)
            )
        ]


_NUMBER_LABEL_BEFORE = re.compile(
    r"(?:number|no\.?|num|नंबर|संख्या|a/c)\s*(?:is|hai|है|:|-)?\s*$", re.IGNORECASE
)


_MAYBE_KEYWORD = re.compile(r"key|token|secret|pass|pwd|auth|cred", re.IGNORECASE)
"""A line without any of these can't hold what the keyword detector looks for."""


class _CredentialRecognizer(EntityRecognizer):
    """A recognizer of credentials in code, with nothing to load."""

    def __init__(self, name: str) -> None:
        super().__init__(supported_entities=["CREDENTIAL"], supported_language=_LANGUAGE, name=name)

    @override
    def load(self) -> None:
        pass


class _SecretsRecognizer(_CredentialRecognizer):
    """detect-secrets' vendor detectors as one Presidio recognizer: each of their patterns, and
    every place a value its keyword detector finds ("api_key: '…'") occurs."""

    _LEFT_OUT = frozenset({"IPPublicDetector", "JwtTokenDetector", "PrivateKeyDetector"})
    """An address isn't a secret; `_CREDENTIAL_PATTERNS` finds JWTs and private keys whole. The
    entropy detectors aren't pattern detectors: line by line, they flag ordinary words."""
    _MIN_SECRET = 6
    """A shorter "secret" is a fragment the detector cut out (a quoted word), not a key."""

    def __init__(self) -> None:
        super().__init__("detect-secrets")
        # Each detector's own patterns, matched whole: what a detector yields is its pattern's
        # first group, which for some is only the key's prefix ("ghp").
        self._patterns: list[re.Pattern[str]] = [
            pattern
            for detector in get_mapping_from_secret_type_to_class().values()
            if issubclass(detector, RegexBasedDetector) and detector.__name__ not in self._LEFT_OUT
            for pattern in cast(Iterable[re.Pattern[str]], detector.denylist)
        ]
        keywords = KeywordDetector()
        # Typed loosely upstream; it takes a line and yields the secret values in it.
        self._keywords = cast(Callable[[str], Iterable[str]], keywords.analyze_string)  # pyright: ignore[reportUnknownMemberType]

    @override
    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        results = [
            RecognizerResult("CREDENTIAL", match.start(), match.end(), 1.0)
            for pattern in self._patterns
            for match in pattern.finditer(text)
        ]
        # The keyword detector yields the quoted value after "api_key:" and the like.
        values = {
            value
            for line in text.splitlines()
            if _MAYBE_KEYWORD.search(line)
            for value in self._keywords(line)
            if len(value.strip()) >= self._MIN_SECRET
        }
        for value in values:
            start = text.find(value)
            while start != -1:
                results.append(RecognizerResult("CREDENTIAL", start, start + len(value), 1.0))
                start = text.find(value, start + len(value))
        return results


_CREDENTIAL_PATTERNS = [
    Pattern(
        "PEM private key",
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY"
        r"(?: BLOCK)?-----",
        1.0,
    ),
    Pattern("JWT", r"\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,}", 1.0),
    Pattern("sk- key", r"\bsk-(?:[a-z]{2,8}-)*[A-Za-z0-9_-]{20,}", 0.9),
    Pattern("Google API key", r"\bAIza[0-9A-Za-z_-]{35}\b", 1.0),
    Pattern(
        "Credentials in a URL",
        r"\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@]{1,64}:[^\s@/]{1,128}@[\w.-]+",
        0.9,
    ),
    # Only a token with a digit or a symbol in it: "Bearer authentication" is prose.
    Pattern(
        "Authorization header",
        r"(?<=\b(?:bearer|basic|token)\s{1,3})(?=[^\s\"'`,;]*[\d._~+/=])[\w.~+/=-]{15,}[\w~+/=-]",
        0.9,
    ),
    Pattern("Razorpay key", r"\brzp_(?:live|test)_[A-Za-z0-9]{14,}", 1.0),
    Pattern("Hugging Face token", r"\bhf_[A-Za-z0-9]{30,}", 1.0),
    Pattern("Google OAuth token", r"\bya29\.[\w-]{20,}", 1.0),
    Pattern("Google OAuth client secret", r"\bGOCSPX-[\w-]{20,}", 1.0),
    Pattern("Shopify token", r"\bshp(?:at|ca|pa|ss)_[a-f0-9]{32}\b", 1.0),
    Pattern("Notion token", r"\b(?:ntn|secret)_[A-Za-z0-9]{40,}", 0.9),
    Pattern("Postman key", r"\bPMAK-[a-f0-9]{24}-[a-f0-9]{34}\b", 1.0),
    Pattern("Doppler token", r"\bdp\.(?:st|sa|ct|pt|scim|audit)\.[\w-]{40,}", 1.0),
    Pattern("Stripe-style key", r"\b(?:sk|rk|whsec)_(?:live|test)?_?[A-Za-z0-9]{20,}", 0.9),
    Pattern("GitHub fine-grained token", r"\bgithub_pat_[A-Za-z0-9_]{60,}", 1.0),
    Pattern("Slack webhook", r"https://hooks\.slack\.com/services/[\w/]{20,}", 1.0),
    Pattern(
        "Signed URL credential",
        r"(?<=[?&](?:[\w.-]*?(?:key|token|sig|signature|secret|password|passwd|auth|credential)"
        r"[\w.-]*)=)[^&#\s]{8,}",
        0.9,
    ),
]

_SECRET_WORDS = (
    r"password|passwd|pwd|passcode|pass\s?phrase|secret(?:\s?key)?|api[\s_-]?key"
    r"|access[\s_-]?(?:key|token)|auth[\s_-]?token|bearer|client[\s_-]?secret|private[\s_-]?key"
    r"|otp|pin|mpin|cvv|पासवर्ड|ओटीपी"
)
_SAID = r"is|was|hai|he|h|tha|है|था"
"""Joining words after which a plain word is prose ("the password is changed", "password hai
change"), not a value; after ":" or "=" it is a value."""
_ASSIGNED_SECRET = re.compile(
    rf"(?<![^\W\d_])(?P<word>{_SECRET_WORDS})(?![^\W\d_])\s*(?:(?:{_SAID})(?![^\W\d_])|:-|:|=>|=|-)\s*"
    r"[\"'`]?(?P<value>[^\s\"'`,;]{4,128})",
    re.IGNORECASE,
)
_SECRET_THEN_SAID = re.compile(
    rf"(?<![^\W\d_])(?P<word>{_SECRET_WORDS})(?![^\W\d_])\s+"
    r"(?P<value>(?=[^\s\"'`,;]*[\d@#$%^&*!?])[^\s\"'`,;]{4,64})\s+"
    r"(?:hai|he|h|tha|है|था|aaya|aya|आया|bheja|bhej|diya)(?![^\W\d_])",
    re.IGNORECASE,
)
"""Hinglish puts the value before the verb: "mera password Tiger@2024 hai", "OTP 482913 aaya"."""
_COUNTED = (
    r"(?:times|baar|rupees?|paise|seconds?|minutes?|hours?|days?|percent|a\s+(?:day|month|week))\b"
)
"""After a number, says it counts something: "we send OTP 5000 times a day"."""
_CODE_DIGITS = re.compile(
    r"(?<![^\W\d_])(?:otp|mpin|cvv|upi\s?pin|atm\s?pin|pin\s?(?:no|number)|verification\s?code"
    r"|security\s?code|one[\s-]time\s?(?:password|code)|ओटीपी)(?![^\W\d_])\W{0,3}"
    rf"(?:(?:{_SAID})\W{{1,3}})?(?P<value>\d(?:[ -]\d){{2,7}}|\d{{2}}(?:[ -]\d{{2}}){{1,3}}"
    rf"|\d{{3}}[ -]\d{{3}}|\d{{3,8}})(?![\d-]|\s\d)(?!\s+{_COUNTED})",
    re.IGNORECASE,
)
"""A one-time or card code followed by its digits, straight or after "is": "OTP 482913", "CVV:
123", "verification code is 482 913" (said in two groups), "OTP is 4 8 2 9 1 3"."""
_PLAIN_WORD = re.compile(r"[^\W\d_]+")
_DESCRIBES = re.compile(
    r"\d{1,4}-?(?:digit|char(?:acter)?|bit|sec(?:ond)?|min(?:ute)?|h(?:ou)?r|day|week|month|year"
    r"|step|factor)s?(?:-[a-z]+)*|\d{1,3}\.\d{1,2}|24[x/*]7"
    r"|required|mandatory|optional|needed|none|null|missing|enabled|disabled|available|pending"
    r"|supported|expired|invalid|valid|string|encrypted|hashed|rotated",
    re.IGNORECASE,
)
"""What is said of a secret rather than the secret: "OTP is 6-digit", "API key: required"."""
_POSTCODE = re.compile(r"[1-9]\d{5}")
_PLACE = re.compile(
    r"(?<![^\W_])(?:deliver(?:y|ed|s)?|address|ship(?:ped|ping|ment)?|courier|postal|postcode"
    r"|pincode|city|road|street|nagar|sector|district|village|pata|पता|डिलीवरी"
    r"|mumbai|delhi|noida|gurgaon|gurugram|bengaluru|bangalore|hyderabad|chennai|kolkata|pune"
    r"|ahmedabad|surat|jaipur|lucknow|kanpur|nagpur|indore|bhopal|patna|vadodara|kochi"
    r"|coimbatore|chandigarh|maharashtra|karnataka|gujarat|rajasthan|kerala|telangana"
    r"|मुंबई|दिल्ली|बेंगलुरु|पुणे|चेन्नई|कोलकाता|हैदराबाद)(?![^\W_])",
    re.IGNORECASE,
)
_PLACE_REACH = 60
_OWN_PIN = re.compile(
    r"(?:upi|atm|card|debit|credit|login|sim|app|door|gate|locker|enter|my|mera|meri|apna|मेरा)\s+$",
    re.IGNORECASE,
)
_PROSE_JOIN = re.compile(rf"(?:(?<![^\W\d_])(?:{_SAID})|-)\s*[\"'`]?$", re.IGNORECASE)


class _AssignedSecretRecognizer(_CredentialRecognizer):
    """The value after "password:", "OTP is", "api_key=", "password hai", and the like, the value
    before a Hinglish verb ("password Tiger@2024 hai"), and the digits after "OTP" or "CVV". A
    plain word after a joining word ("the password is changed") is prose, not a value."""

    @override
    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        results: list[RecognizerResult] = []
        for match in _ASSIGNED_SECRET.finditer(text):
            joined = _PROSE_JOIN.search(text[match.start() : match.start("value")])
            if (joined and _PLAIN_WORD.fullmatch(match["value"])) or _no_secret(match):
                continue
            results.append(_credential(match))
        for pattern in (_SECRET_THEN_SAID, _CODE_DIGITS):
            results.extend(
                _credential(match) for match in pattern.finditer(text) if not _no_secret(match)
            )
        return results


def _no_secret(match: re.Match[str]) -> bool:
    """Whether what follows a word for a secret only describes one ("OTP is 6-digit"), or is a
    postcode: six digits after "PIN" where a place or a delivery is named. Anywhere else those
    may be a UPI PIN, so they count as a secret."""
    if _DESCRIBES.fullmatch(_bare(match["value"])):
        return True
    if "word" not in match.re.groupindex or match["word"].casefold() != "pin":
        return False
    text, start = match.string, match.start("word")
    return (
        _POSTCODE.fullmatch(_bare(match["value"])) is not None
        and _PLACE.search(text, max(0, start - _PLACE_REACH), match.end() + _PLACE_REACH)
        is not None
        and _OWN_PIN.search(text[max(0, start - 20) : start]) is None
    )


def _credential(match: re.Match[str]) -> RecognizerResult:
    """The value, without the full stop or bracket that ends the sentence around it."""
    start = match.start("value")
    return RecognizerResult("CREDENTIAL", start, start + len(_bare(match["value"])), 0.9)


def _bare(value: str) -> str:
    return value.rstrip(".!?)]:")


_DOTTED_CARD = Pattern(
    "Card in dotted groups", r"\b(?:4\d{3}|5[0-5]\d{2}|6\d{3}|3\d{3})(?:\.\d{4}){2}\.\d{1,7}\b", 0.3
)
"""Presidio's card pattern allows spaces and hyphens between groups; people write dots too."""


_TOKEN_LIKE = re.compile(r"(?<![\w+/=-])[A-Za-z0-9_+/=-]{32,256}(?![\w+/=-])")
_URL = re.compile(r"\b(?:https?|s3|gs|ftp)://\S+", re.IGNORECASE)
_MIN_ENTROPY = 4.2
"""Bits a character a token must carry to read as random: a random 32-character base62 key
carries about 4.6; a long camelCase name or a file path under 4."""


class _RandomTokenRecognizer(_CredentialRecognizer):
    """A long, random-looking token of mixed case with digits or symbols that no vendor pattern
    knows: a Paytm or AWS secret key, a session token. Not one inside a link's path (a document id),
    which the signed-URL pattern covers where it carries a key; not a UUID or a hash, which
    have no capitals."""

    @override
    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        links = [(link.start(), link.end()) for link in _URL.finditer(text)]
        return [
            RecognizerResult("CREDENTIAL", match.start(), match.end(), 0.6)
            for match in _TOKEN_LIKE.finditer(text)
            if _random(match[0]) and not any(s <= match.start() < e for s, e in links)
        ]


_PASSWORD_SYMBOLS = "@#$%&!*^~"
_PASSWORD_SHAPED = (
    rf"(?<![\w{_PASSWORD_SYMBOLS}./-])"
    rf"(?=[A-Za-z0-9{_PASSWORD_SYMBOLS}]{{0,63}}[A-Za-z])"
    rf"(?=[A-Za-z0-9{_PASSWORD_SYMBOLS}]{{0,63}}\d)"
    rf"(?=[A-Za-z0-9{_PASSWORD_SYMBOLS}]{{0,62}}[{_PASSWORD_SYMBOLS}][A-Za-z0-9])"
    rf"(?![A-Za-z0-9]{{1,64}}@[A-Za-z]{{2,64}}(?![\w{_PASSWORD_SYMBOLS}]))"
    rf"[A-Za-z0-9][A-Za-z0-9{_PASSWORD_SYMBOLS}]{{7,63}}"
    rf"(?![\w{_PASSWORD_SYMBOLS}/-]|\.\w)"
)
"""A word of letters and digits with a symbol inside ("Tiger@2026", "Summer#26x"): a password
in any language, said after any word for one or none. Not an email, a UPI id ("anita99@axisbank"),
a link, a handle or a hashtag (no "." inside, no leading "@" or "#"), nor code ("+", "=" and "_"
aren't symbols here). Each lookahead is bounded, so a long run of symbols stays linear."""


_NOT_PASSWORD_SHAPED = re.compile(
    r"(?-i:(?:US|A|AU|C|CA|S|SG|HK|NZ|R)D?\$)\d+(?:k|m|mn|bn?|million|billion|cr|lakh)?"
    r"|(?-i:(?:100|[1-9]?\d)%[a-z]{3,})"
    r"|(?-i:[A-Z]{1,3}&[A-Z]{1,3}(?:FY)?(?:20)?\d\d)",
    re.IGNORECASE,
)
"""Ordinary words of that shape: "US$50000", "50%discount", "AT&T2026"."""


class _PasswordShapedRecognizer(PatternRecognizer):
    @override
    def invalidate_result(self, pattern_text: str) -> bool:
        return _NOT_PASSWORD_SHAPED.fullmatch(pattern_text) is not None


def _random(token: str) -> bool:
    uppers, lowers = sum(c.isupper() for c in token), sum(c.islower() for c in token)
    others = len(token) - uppers - lowers
    if min(uppers, lowers, others) < 2:
        return False
    frequencies = [token.count(c) / len(token) for c in set(token)]
    return -sum(f * math.log2(f) for f in frequencies) >= _MIN_ENTROPY


class _IpRecognizer(PatternRecognizer):
    """IPv4 and IPv6 addresses that parse as one. "1.2.3.4" with every part under 10 is a
    section number, not an address."""

    def __init__(self) -> None:
        octet = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
        super().__init__(
            supported_entity="IP_ADDRESS",
            name="IP address",
            patterns=[
                Pattern("IPv4", rf"(?<![\w.]){octet}(?:\.{octet}){{3}}(?![\w]|\.\d)", 0.6),
                Pattern("IPv6", r"(?<![\w:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{1,4}(?![\w:])", 0.6),
            ],
        )

    @override
    def validate_result(self, pattern_text: str) -> bool | None:
        try:
            address = ipaddress.ip_address(pattern_text)
        except ValueError:
            return False
        if address.version == 4:
            return any(int(part) >= 10 for part in pattern_text.split("."))
        return pattern_text.count(":") >= 2 and sum(c.isalnum() for c in pattern_text) >= 4


_STATES = (
    "AN|AP|AR|AS|BR|CH|CG|DD|DL|DN|GA|GJ|HR|HP|JK|JH|KA|KL|LA|LD|MP|MH|MN|ML|MZ|NL|OD|OR|PY|PB"
    "|RJ|SK|TN|TS|TR|UP|UK|UA|WB"
)
_DAY = r"(?:0?[1-9]|[12]\d|3[01])"
_MONTH_NUMBER = r"(?:0?[1-9]|1[0-2])"
_MONTH_NAME = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_YEAR = r"(?:19|20)\d{2}"


_UPI_HANDLES = (
    "apl",
    "axisb",
    "axl",
    "barodampay",
    "ibl",
    "icici",
    "idfcbank",
    "ikwik",
    "jupiteraxis",
    "kotak",
    "okaxis",
    "okhdfcbank",
    "okicici",
    "oksbi",
    "paytm",
    "pingpay",
    "pnb",
    "rbl",
    "sbi",
    "slice",
    "upi",
    "waaxis",
    "wahdfcbank",
    "waicici",
    "wasbi",
    "ybl",
    "yapl",
    "yesbank",
)


def _recognizers() -> list[EntityRecognizer]:
    return [
        _PhoneRecognizer(supported_regions=_PHONE_REGIONS),
        _PhoneNearAWordRecognizer(),
        PatternRecognizer(
            supported_entity="PHONE_NUMBER",
            name="phone number with a comma",
            patterns=[
                # A comma alone joins two prices, so the words before must call it a number.
                Pattern(
                    "five digits, a comma, five digits",
                    r"(?<=(?:(?<!\b(?:order|invoice|ticket|serial|part|batch)\s)\bnumber|नंबर"
                    r"|\b(?:mobile|phone|whatsapp|call|dial))(?:\s+(?:me|on|is|hai|है))*\W{1,3})"
                    r"[6-9]\d{4}\s?,\s?\d{5}(?![\d,])",
                    0.6,
                )
            ],
        ),
        EmailRecognizer(),
        CreditCardRecognizer(
            patterns=[*CreditCardRecognizer.PATTERNS, _DOTTED_CARD],
            replacement_pairs=[("-", ""), (" ", ""), (".", "")],
        ),
        IbanRecognizer(),
        CryptoRecognizer(),
        UsSsnRecognizer(),
        _AadhaarRecognizer(),
        InPanRecognizer(patterns=[*_PAN_PATTERNS, _SPELT_PAN]),
        InPassportRecognizer(context=[*InPassportRecognizer.CONTEXT, "पासपोर्ट"]),
        InVoterRecognizer(),
        _BankAccountRecognizer(
            supported_entity="IN_BANK_ACCOUNT",
            name="Indian bank account",
            patterns=[
                Pattern("9-18 digits", r"\b\d{9,18}\b", 0.1),
                # "a/c" is three tokens, so no context word: the pattern says it instead.
                # Presidio matches with the `regex` module, which allows this lookbehind.
                Pattern(
                    "after a/c",
                    r"(?<=\ba/c\.?\s{0,3}(?:no\.?|number|#)?\s{0,3}:?\s{0,3})\d{9,18}\b",
                    0.6,
                ),
                Pattern(
                    "account number in groups",
                    r"(?<=(?:\b(?:account|acct|a/c|khata)|अकाउंट|खाता)\.?\s{0,3}"
                    r"(?:number|no\b\.?|नंबर|संख्या)(?:\s*[:-]|\s+(?:is|hai|है))?\s{0,3})"
                    r"(?=(?:\d[ -]?){9,18}(?!\d))\d{2,6}(?:[ -]\d{2,6}){1,6}(?![ -]?\d)",
                    0.6,
                ),
            ],
            context=["account", "acct", "acc", "khata", "beneficiary", "ifsc", "अकाउंट", "खाता"],
        ),
        PatternRecognizer(
            supported_entity="IN_UPI",
            name="UPI id",
            patterns=[
                Pattern(
                    "UPI id",
                    rf"\b[\w.-]{{2,64}}@(?:{'|'.join(_UPI_HANDLES)})\b(?!\.[a-z])",
                    0.85,
                ),
                # Any other bank's handle: an address with no domain after the "@".
                Pattern(
                    "UPI-like id",
                    r"(?<![\w.@-])[\w.-]{2,64}@[a-z][a-z0-9]{1,19}(?!\.[a-z0-9])(?![\w@-])",
                    0.45,
                ),
            ],
            context=["upi", "gpay", "phonepe", "paytm", "vpa"],
        ),
        PatternRecognizer(
            supported_entity="IN_GSTIN",
            name="Sole proprietor's GSTIN",
            patterns=[
                Pattern(
                    "GSTIN with a person's PAN",
                    r"\b\d{2}[A-Z]{3}P[A-Z]\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b",
                    0.85,
                )
            ],
            context=["gst", "gstin"],
        ),
        PatternRecognizer(
            supported_entity="IN_DRIVING_LICENCE",
            name="Indian driving licence",
            patterns=[
                Pattern(
                    "state, office, year, number",
                    rf"\b(?:{_STATES})[ -]?\d{{2}}[ -]?{_YEAR}[ -]?\d{{7}}\b",
                    0.6,
                )
            ],
            context=["licence", "license", "driving"],
        ),
        PatternRecognizer(
            supported_entity="DATE_OF_BIRTH",
            name="date of birth",
            # A date is what meetings are about: only one beside a word like "born" is a birth.
            patterns=[
                Pattern("d/m/y", rf"\b{_DAY}[/.-]{_MONTH_NUMBER}[/.-]{_YEAR}\b", 0.1),
                Pattern("y-m-d", rf"\b{_YEAR}-{_MONTH_NUMBER}-{_DAY}\b", 0.1),
                Pattern(
                    "d month y", rf"\b{_DAY}(?:st|nd|rd|th)?\s+{_MONTH_NAME},?\s+{_YEAR}\b", 0.1
                ),
                Pattern(
                    "month d, y", rf"\b{_MONTH_NAME}\s+{_DAY}(?:st|nd|rd|th)?,?\s+{_YEAR}\b", 0.1
                ),
            ],
            context=["dob", "birth", "born", "birthday", "जन्म", "janm", "janam"],
        ),
        PatternRecognizer(
            supported_entity="CREDENTIAL",
            name="AWS secret access key",
            patterns=[
                Pattern(
                    "40 base64 characters",
                    r"(?<![A-Za-z0-9/+])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])",
                    0.1,
                )
            ],
            context=["aws", "secret", "access"],
        ),
        _IpRecognizer(),
        _RandomTokenRecognizer("random token"),
        _PasswordShapedRecognizer(
            supported_entity="CREDENTIAL",
            name="password-shaped",
            patterns=[Pattern("letters, digits and a symbol", _PASSWORD_SHAPED, 0.5)],
        ),
        PatternRecognizer(
            supported_entity="CREDENTIAL", name="credential", patterns=_CREDENTIAL_PATTERNS
        ),
        _AssignedSecretRecognizer("assigned secret"),
        _SecretsRecognizer(),
    ]


@cache
def _analyzer() -> AnalyzerEngine:
    """Built once per process, on first use: a few hundred milliseconds."""
    registry = RecognizerRegistry(supported_languages=[_LANGUAGE])
    for recognizer in _recognizers():
        registry.add_recognizer(recognizer)
    return AnalyzerEngine(
        registry=registry,
        nlp_engine=_Tokens(),
        supported_languages=[_LANGUAGE],
        default_score_threshold=SCORE_THRESHOLD,
        context_aware_enhancer=_Context(),
    )


def warm_up() -> None:
    """Build the analyzer now, so the first request doesn't pay for it."""
    find("+91 98765 43210")


def find(text: str) -> list[Found]:
    """Every identifier and credential in `text`, in order, none overlapping, read as
    `normalising` reads it (spoken digits, spelt-out addresses, invisible characters) and
    placed where it stands in `text`. Where two matches overlap, a credential wins, then the
    longer (a PEM block over a key inside it, an email over a UPI id).

    What each line holds is remembered (`_Seen`), by the line and the words either side that
    are read with it: the same Transcript goes out again with every question, one line longer,
    and only its new lines and the ones just before them are read."""
    lines = list(_lines(text))
    keys = [
        _key(text[_lead(text, start) : start], text[start:end], text[end : _tail(text, end)])
        for start, end in lines
    ]
    held = _SEEN.recall(keys)
    found: list[Found] = []
    n = 0
    while n < len(lines):
        if held[n] is not None:
            n += 1
            continue
        first = n
        while n < len(lines) and held[n] is None:
            n += 1
        for at, line in enumerate(_read(text, lines[first:n]), start=first):
            held[at] = line
            _SEEN.keep(keys[at], lines[at][1] - lines[at][0], line)
    for (start, _), line in zip(lines, held, strict=True):
        found.extend(Found(kind, start + at, start + to) for kind, at, to in line or ())
    return found


type _Line = tuple[tuple[Kind, int, int], ...]
"""What a line holds: each identifier's kind and span within the line."""


def _read(text: str, lines: list[tuple[int, int]]) -> list[_Line]:
    """What each of `lines`, consecutive lines of `text`, holds, read together in one pass with
    the words either side. A match running over several lines gives each its own part."""
    since = _lead(text, lines[0][0])
    read = normalised(text[since : _tail(text, lines[-1][1])])
    results = _analyzer().analyze(text=read.text, language=_LANGUAGE)
    found = _without_overlaps(
        Found(_ENTITY_KINDS[result.entity_type], *read.span(result.start, result.end))
        for result in results
    )
    starts = [start - since for start, _ in lines]
    ends = [end - since for _, end in lines]
    held: list[list[tuple[Kind, int, int]]] = [[] for _ in lines]
    for each in found:
        for n in range(bisect.bisect_right(ends, each.start), len(lines)):
            if starts[n] >= each.end:
                break
            part = max(each.start, starts[n]), min(each.end, ends[n])
            held[n].append((each.kind, part[0] - starts[n], part[1] - starts[n]))
    return [tuple(line) for line in held]


def _lines(text: str) -> Iterator[tuple[int, int]]:
    """Where each line of `text` with anything on it starts and ends; a PEM block's lines are
    one, as the block is one credential."""
    last_end = text.rfind(_PEM_END)
    at = 0
    while at < len(text):
        end = _line_end(text, at)
        begin = text.find(_PEM_BEGIN, at, end)
        if 0 <= begin < last_end:
            end = _line_end(text, text.find(_PEM_END, begin))
        if text[at:end].strip():
            yield at, end
        at = end + 1


def _line_end(text: str, at: int) -> int:
    end = text.find("\n", at)
    return len(text) if end < 0 else end


_PEM_BEGIN = "-----BEGIN "
_PEM_END = "-----END"
_REACH_WORDS = 12
"""Words either side of a line read with it: enough for its context, and for a number or an
address wrapped onto the next line."""
_REACH_CHARS = 200


_WORDS = re.compile(rf"(?:\s*\S*){{{_REACH_WORDS}}}")
"""`_REACH_WORDS` words, each with the space before it; always matches, in one pass."""


def _lead(text: str, start: int) -> int:
    """Where the words read before `text[start]` start: matched on the reach reversed, so the
    regex engine walks back instead of Python."""
    back = text[max(0, start - _REACH_CHARS) : start][::-1]
    matched = _WORDS.match(back)
    return start - (matched.end() if matched else 0)


def _tail(text: str, end: int) -> int:
    """Where the words read after `text[:end]` end."""
    matched = _WORDS.match(text, end, end + _REACH_CHARS)
    return matched.end() if matched else end


def _key(lead: str, line: str, tail: str) -> bytes:
    """A line's key in `_Seen`: a hash, never the text, which may be a credential."""
    return hashlib.blake2b(f"{lead}\0{line}\0{tail}".encode(), digest_size=16).digest()


class _Seen:
    """What each line held, by `_key`, the least recently used forgotten once the lines
    remembered come to more than `characters`."""

    def __init__(self, characters: int) -> None:
        self._limit = characters
        self._size = 0
        self._lines: OrderedDict[bytes, tuple[int, _Line]] = OrderedDict()
        self._lock = threading.Lock()

    def recall(self, keys: list[bytes]) -> list[_Line | None]:
        with self._lock:
            held: list[_Line | None] = []
            for key in keys:
                remembered = self._lines.get(key)
                if remembered is None:
                    held.append(None)
                    continue
                self._lines.move_to_end(key)
                held.append(remembered[1])
            return held

    def keep(self, key: bytes, size: int, line: _Line) -> None:
        with self._lock:
            if key in self._lines:
                return
            self._lines[key] = (size, line)
            self._size += size
            while self._size > self._limit:
                _, (forgotten, _) = self._lines.popitem(last=False)
                self._size -= forgotten

    def keys(self) -> list[bytes]:
        with self._lock:
            return list(self._lines)


_SEEN_CHARACTERS = 20_000_000
"""Lines' worth remembered: about 100 two-hour Transcripts. Each costs a hash and its spans,
not its text."""
_SEEN = _Seen(_SEEN_CHARACTERS)


_PRIORITY = {Kind.BANK_ACCOUNT: 0}
_OVER_A_TOKEN = frozenset({Kind.CRYPTO})
"""Kinds that win over a credential found at exactly the same place: a wallet address passes a
checksum no random token does, and the same span leaves nothing of the token behind."""


def _without_overlaps(found: Iterable[Found]) -> list[Found]:
    found = list(found)
    validated = {(f.start, f.end) for f in found if f.kind in _OVER_A_TOKEN}
    found = [f for f in found if not (f.kind is Kind.CREDENTIAL and (f.start, f.end) in validated)]
    kept: list[Found] = []
    # A credential first whatever its length, so no number found inside a token (as a phone
    # number) can leave the rest of the token behind. Then the longest; on a tie a bank
    # account, which is only found next to words like "account": so a 14-digit account
    # number that happens to pass the card checksum is still an account number.
    ranked = sorted(
        found,
        key=lambda f: (
            f.kind is not Kind.CREDENTIAL,
            -(f.end - f.start),
            _PRIORITY.get(f.kind, 1),
            f.start,
        ),
    )
    starts: list[int] = []
    for candidate in ranked:
        # Kept spans never overlap, so only the ones either side of it can.
        n = bisect.bisect_left(starts, candidate.start)
        if n > 0 and kept[n - 1].end > candidate.start:
            continue
        if n < len(kept) and kept[n].start < candidate.end:
            continue
        starts.insert(n, candidate.start)
        kept.insert(n, candidate)
    return kept
