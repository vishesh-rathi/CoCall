"""`transcript.code_mixing.Transliterator`, standing in for Sarvam's transliteration."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from app.transcript.code_mixing import TransliterationError


@dataclass
class FakeTransliterator:
    """Rewrites text as `latin` and `native` say, otherwise as `latin(<text>)` and unchanged,
    recording every request; `fails` and `native_fails` make each direction fail."""

    latin: Mapping[str, str] = field(default_factory=dict[str, str])
    native: Mapping[str, str] = field(default_factory=dict[str, str])
    fails: bool = False
    native_fails: bool = False
    requests: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])
    native_requests: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def to_latin(self, text: str, language: str | None) -> str:
        self.requests.append((text, language))
        if self.fails:
            raise TransliterationError("Sarvam is down")
        return self.latin.get(text, f"latin({text})")

    async def to_native(self, text: str, language: str) -> str:
        self.native_requests.append((text, language))
        if self.native_fails:
            raise TransliterationError("Sarvam is down")
        return self.native.get(text, text)
