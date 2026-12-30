import pytest

from app.transcript.romanised import heard_language


@pytest.mark.parametrize(
    ("text", "tagged", "language"),
    [
        ("Hey CoCall, kaise ho tum? CoCall.", "en-IN", "hi-IN"),
        ("Kya tum Hindi mein baat kar sakte ho?", "en-IN", "hi-IN"),
        ("Can you tell me ki pricing kya hai", "en-IN", "hi-IN"),  # Hinglish is Hindi
        ("pricing ke baare mein batao", None, "hi-IN"),
        ("Hey CoCall, what's the repo rate?", "en-IN", "en-IN"),
        ("Haan, so the pricing is fine for us.", "en-IN", "en-IN"),  # one Hindi word
        ("I think we should do it to the main branch.", "en-IN", "en-IN"),
        ("ये testing के लिए है", "hi-IN", "hi-IN"),
        ("Kya tum Tamil bol sakte ho?", "ta-IN", "ta-IN"),  # only an English tag is doubted
        ("Hello", None, None),
    ],
)
def test_hindi_saaras_tagged_as_english_is_heard_as_hindi(
    text: str, tagged: str | None, language: str | None
) -> None:
    assert heard_language(text, tagged) == language
