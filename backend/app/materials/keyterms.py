"""Keyterms for speech-to-text, picked from a Material by the fast model."""

from collections.abc import Sequence

from pydantic import BaseModel

from app.llm import Model, untrusted

_SAMPLE_CHARS = 200_000
"""Names and jargon recur, so the start of a long Material is enough to find them."""
MAX_KEYTERMS = 50
"""Sarvam's limit per stream, each at most `MAX_KEYTERM_CHARS`."""
MAX_KEYTERM_CHARS = 64
AGENT_KEYTERM = "CoCall"
"""Always one of a meeting's keyterms, so the Wake Phrase is heard as the Agent's name."""

_SYSTEM = f"""You help a speech-to-text system transcribe a sales or client call accurately.
From the document, pick the terms it is most likely to mishear: names of people, companies and
products, brand and technical terms, acronyms, and unusual words, in the spelling the document
uses. Skip common words a speech recogniser already knows. Most distinctive first, at most
{MAX_KEYTERMS}, each at most {MAX_KEYTERM_CHARS} characters."""


class _Keyterms(BaseModel):
    # Not limited in the schema: a provider that ignores a limit would fail the whole answer.
    keyterms: list[str]


async def pick_keyterms(model: Model, text: str) -> Sequence[str]:
    """The terms in `text` that speech-to-text is likely to mishear; raises ModelError."""
    answer = await model.answer(
        task="pick-keyterms",
        system=_SYSTEM,
        prompt=f"<document>\n{untrusted(text[:_SAMPLE_CHARS])}\n</document>",
        schema=_Keyterms,
        max_output_tokens=2_000,
    )
    return answer.keyterms
