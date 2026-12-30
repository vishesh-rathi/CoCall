"""The Wake Phrase matcher on text as Sarvam writes it, in every script it may use."""

import unicodedata

import pytest

from app.voice.wake import addressed, ends_sentence


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("Hey CoCall, what did we agree on pricing?", "what did we agree on pricing?"),
        ("hi cocall what is the rollout date", "what is the rollout date"),
        ("OK CoCall. Summarise the call.", "Summarise the call."),
        ("Okay co-call, next steps?", "next steps?"),
        ("Arre CoCall, discount kitna tha?", "discount kitna tha?"),
        ("Hey co call how many seats", "how many seats"),
        ("Hey ko kol, timeline?", "timeline?"),
        ("Hey Cocal, timeline?", "timeline?"),
        ("CoCall, pricing kya bola tha?", "pricing kya bola tha?"),
        ("CoCall: who owns the rollout?", "who owns the rollout?"),
        ("Theek hai. CoCall, pricing kya bola tha?", "pricing kya bola tha?"),
        ("Hey CoCall", ""),
        ("CoCall", ""),
        ("CoCall.", ""),
    ],
)
def test_latin_wake_phrases(text: str, question: str) -> None:
    assert addressed(text) == question


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("हे कोकॉल, प्राइसिंग क्या बोला था?", "प्राइसिंग क्या बोला था?"),
        ("को कॉल, डिस्काउंट कितना था?", "डिस्काउंट कितना था?"),
        ("अरे कोकोल टाइमलाइन क्या है", "टाइमलाइन क्या है"),
        ("ओके कोकल, अगला कदम?", "अगला कदम?"),
        ("হেই কোকল, দাম কত?", "দাম কত?"),
        ("কোকাল, দাম কত?", "দাম কত?"),
        ("ஹே கோகால், விலை என்ன?", "விலை என்ன?"),
        ("கோ கால், விலை என்ன?", "விலை என்ன?"),
        ("హే కోకాల్, ధర ఎంత?", "ధర ఎంత?"),
        ("ಹೇ ಕೋಕಾಲ್, ಬೆಲೆ ಎಷ್ಟು?", "ಬೆಲೆ ಎಷ್ಟು?"),
        ("ഹേ കോകോൾ, വില എത്ര?", "വില എത്ര?"),
        ("હે કોકૉલ, કિંમત કેટલી?", "કિંમત કેટલી?"),
        ("ਹੇ ਕੋਕਾਲ, ਕੀਮਤ ਕਿੰਨੀ?", "ਕੀਮਤ ਕਿੰਨੀ?"),
        ("ହେ କୋକଲ, ଦାମ କେତେ?", "ଦାମ କେତେ?"),
    ],
)
def test_native_script_wake_phrases(text: str, question: str | None) -> None:
    assert addressed(text) == question


def test_zero_width_joiners_and_decomposed_vowel_signs_are_normalised() -> None:
    decomposed = unicodedata.normalize("NFD", "ഹേ കോകോൾ, വില?")
    assert addressed(decomposed) == "വില?"
    assert addressed("हे को‍कॉल, प्राइसिंग?") == "प्राइसिंग?"


@pytest.mark.parametrize(
    "text",
    [
        "We use CoCall for this.",
        "We use CoCall, it is good.",
        "Pricing pe CoCall ne kya kaha?",
        "Co-calling is what we do.",
        "Local deployment is fine.",
        "Local, please.",
        "Hey local team, update?",
        "Cold call, then email.",
        "Hey cold call list?",
        "Hey, recall the pricing.",
        "Cool, let's move on.",
        "CoCall is great",
        "CoCall pricing kya hai",
        "लोकल, ठीक है?",
        "हम कोकॉल यूज़ करते हैं।",
        "রাম কে কল করো।",
        "",
    ],
)
def test_not_a_wake_phrase(text: str) -> None:
    assert addressed(text) is None


def test_text_continuing_a_sentence_only_counts_from_its_next_sentence() -> None:
    assert addressed("CoCall, for this.", mid_sentence=True) is None
    assert addressed("for this. CoCall, pricing?", mid_sentence=True) == "pricing?"


@pytest.mark.parametrize(
    ("text", "ends"),
    [("Done.", True), ("Kya?", True), ("ठीक है।", True), ('He said "yes."', True), ("", True)],
)
def test_sentence_ends(text: str, ends: bool) -> None:
    assert ends_sentence(text) is ends


def test_text_without_a_sentence_end_continues_it() -> None:
    assert ends_sentence("we use") is False
