import pytest

from app.transcript.faithful import faithful, spelled


@pytest.mark.parametrize(
    ("native", "sarvam", "said"),
    [
        (  # What a meeting really showed: Gujarati, rewritten by Sarvam as Hindi.
            "હા, બિલકુલ સાંભળી શકું છું. બોલો, હું અહીં જ છું.",
            "Ha, bilkul suni sakun chhun. Bolo, hun yahan hi hun.",
            "Ha, bilkul sambhali sakun chhun. Bolo, hun ahin ja chhun.",
        ),
        (
            "હું તમને સાંભળી શકું છું અને મીટિંગમાં જે વાત થાય છે",
            "Hun aapne suni shakun hun ane meeting ma je vaat thaay chhe",
            "Hun tamne sambhali shakun chhun ane meeting ma je vaat thaay chhe",
        ),
        (
            "আমি আপনার কথা শুনতে পাচ্ছি।",
            "Maine aapke kaathi sunne paachchi.",
            "Ami apnar katha shunte paachchi.",
        ),
        (
            "சொல்லுங்கள், நான் இங்கேயே இருக்கிறேன்",
            "Sollundi, naan ikkende irukkiren",
            "Sollungal, naan ingeye irukkiren",
        ),
        (
            "ਹਾਂ, ਮੈਂ ਤੁਹਾਨੂੰ ਸੁਣ ਸਕਦਾ ਹਾਂ।",
            "Haan, main aapko sun sakda han.",
            "Haan, main tuhanun sun sakda han.",
        ),
        ("ನನಗೆ ಕೇಳಿಸುತ್ತಿದೆ.", "Mujhe kahi rahit.", "Nanage kelisuttide."),
        ("और मुताबिक", "ane anusaar", "Aur mutabik"),
    ],
)
def test_a_word_sarvam_replaced_is_spelled_out_as_said(native: str, sarvam: str, said: str) -> None:
    assert faithful(native, sarvam) == said


@pytest.mark.parametrize(
    ("native", "sarvam"),
    [
        (
            "यह बिल लोकसभा में पास हुआ या नहीं। पहले मैंने द हिंदू के",
            "Yah Bill Lok Sabha mein pass hua ya nahi. Pehle maine The Hindu ke",
        ),
        ("कई वित्तीय वेबसाइटों, आरबीआई का रेपो रेट", "Kai vittiya website-on, RBI ka repo rate"),
        ("आप लोग एक कार डिज़ाइन करेंगे", "Aap log ek car design karenge"),
        ("ये testing के लिए है, ₹40 लाख", "Ye testing ke liye hai, ₹40 lakh"),
        ("मी इथेच आहे आणि मीटिंगमध्ये लक्ष देतोय.", "Mi ithech ahe ani meeting-madhye laksh detoy."),
    ],
)
def test_sarvams_spelling_of_the_words_said_is_kept(native: str, sarvam: str) -> None:
    assert faithful(native, sarvam) == sarvam


def test_names_and_figures_already_in_latin_are_never_changed() -> None:
    assert faithful("Priya ને ₹40.5 લાખ આપો", "Prya ne 45 lakh aapo") == "Priya ne ₹40.5 lakh aapo"


def test_a_script_not_known_here_keeps_sarvams_text() -> None:
    assert faithful("میں یہاں ہوں", "Main yahan hun") == "Main yahan hun"


@pytest.mark.parametrize(("native", "sarvam"), [("", ""), ("नमस्ते", ""), ("।", "।")])
def test_little_or_nothing_from_sarvam_loses_no_word(native: str, sarvam: str) -> None:
    assert len(faithful(native, sarvam).split()) == len(native.split())


@pytest.mark.parametrize(
    ("word", "typed"),
    [
        ("राम", "ram"),
        ("मुख्य", "mukhya"),
        ("विषय", "vishay"),
        ("તમને", "tamne"),
        ("ज्ञान", "gyan"),
        ("മീറ്റിംഗ്", "mitting"),
        ("२०२६।", "2026."),
    ],
)
def test_a_word_is_spelled_the_way_it_is_typed(word: str, typed: str) -> None:
    assert spelled(word) == typed
