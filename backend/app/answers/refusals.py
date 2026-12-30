"""What the Agent says when someone in the meeting asks it to make a document, deck or
spreadsheet (ADR 0019): only the Owner's team may, from their Companion Panel, so it refuses
upfront with fixed wording, never the model's, and makes nothing. The reason names nobody's
Materials and none of the Panel's other features.

In chat the refusal is always English, the meeting chat's language for everything CoCall posts;
spoken, it is in the language the request was made in. The non-English wordings are best
efforts, to be checked by native speakers.
"""

from dataclasses import dataclass

from app.transcript.model import language_tag


@dataclass(frozen=True, slots=True)
class _Refusal:
    sentence: str
    """The refusal, with `{team}` where whose team may ask goes."""
    named: str
    """`{owner}`'s team."""
    unnamed: str
    """The team of an Owner with no name: the host's."""

    def said(self, owner: str | None) -> str:
        name = (owner or "").strip()
        team = self.named.format(owner=name) if name else self.unnamed
        return self.sentence.format(team=team)


_ENGLISH = "en"
_REFUSALS: dict[str, _Refusal] = {
    "en": _Refusal(
        "Sorry, I can't make documents, decks or spreadsheets from the meeting. "
        "Only {team} can request those, from their CoCall panel.",
        "{owner}'s team",
        "the host's team",
    ),
    "hi": _Refusal(
        "माफ़ कीजिए, मैं मीटिंग से डॉक्यूमेंट, डेक या स्प्रेडशीट नहीं बना सकता। "
        "ये सिर्फ़ {team} अपने CoCall पैनल से माँग सकती है।",
        "{owner} की टीम",
        "होस्ट की टीम",
    ),
    "bn": _Refusal(
        "দুঃখিত, আমি মিটিং থেকে ডকুমেন্ট, ডেক বা স্প্রেডশিট বানাতে পারি না। "
        "এগুলো শুধু {team} তাদের CoCall প্যানেল থেকে চাইতে পারে।",
        "{owner}-এর টিম",
        "হোস্টের টিম",
    ),
    "gu": _Refusal(
        "માફ કરશો, હું મીટિંગમાંથી ડોક્યુમેન્ટ, ડેક કે સ્પ્રેડશીટ બનાવી શકતો નથી. "
        "એ ફક્ત {team} એમના CoCall પેનલમાંથી માંગી શકે છે.",
        "{owner}ની ટીમ",
        "હોસ્ટની ટીમ",
    ),
    "kn": _Refusal(
        "ಕ್ಷಮಿಸಿ, ನಾನು ಮೀಟಿಂಗ್‌ನಿಂದ ಡಾಕ್ಯುಮೆಂಟ್, ಡೆಕ್ ಅಥವಾ ಸ್ಪ್ರೆಡ್‌ಶೀಟ್ ಮಾಡಲು ಆಗುವುದಿಲ್ಲ. "
        "ಅವನ್ನು {team} ಮಾತ್ರ ತಮ್ಮ CoCall ಪ್ಯಾನೆಲ್‌ನಿಂದ ಕೇಳಬಹುದು.",
        "{owner} ಅವರ ತಂಡ",
        "ಹೋಸ್ಟ್ ಅವರ ತಂಡ",
    ),
    "mr": _Refusal(
        "माफ करा, मी मीटिंगमधून डॉक्युमेंट, डेक किंवा स्प्रेडशीट बनवू शकत नाही. "
        "ते फक्त {team} त्यांच्या CoCall पॅनेलमधून मागू शकते.",
        "{owner} यांची टीम",
        "होस्टची टीम",
    ),
    "pa": _Refusal(
        "ਮਾਫ਼ ਕਰਨਾ, ਮੈਂ ਮੀਟਿੰਗ ਤੋਂ ਡੌਕਿਊਮੈਂਟ, ਡੈੱਕ ਜਾਂ ਸਪ੍ਰੈੱਡਸ਼ੀਟ ਨਹੀਂ ਬਣਾ ਸਕਦਾ। "
        "ਇਹ ਸਿਰਫ਼ {team} ਆਪਣੇ CoCall ਪੈਨਲ ਤੋਂ ਮੰਗ ਸਕਦੀ ਹੈ।",
        "{owner} ਦੀ ਟੀਮ",
        "ਹੋਸਟ ਦੀ ਟੀਮ",
    ),
    "ta": _Refusal(
        "மன்னிக்கவும், மீட்டிங்கிலிருந்து டாக்குமெண்ட், டெக் அல்லது ஸ்ப்ரெட்ஷீட் என்னால் "
        "உருவாக்க முடியாது. அவற்றை {team} மட்டுமே தங்கள் CoCall பேனலில் இருந்து கேட்க முடியும்.",
        "{owner} அவர்களின் குழு",
        "ஹோஸ்டின் குழு",
    ),
    "te": _Refusal(
        "క్షమించండి, మీటింగ్ నుండి నేను డాక్యుమెంట్, డెక్ లేదా స్ప్రెడ్‌షీట్ తయారు చేయలేను. "
        "వాటిని {team} మాత్రమే తమ CoCall ప్యానెల్ నుండి అడగగలదు.",
        "{owner} గారి టీమ్",
        "హోస్ట్ టీమ్",
    ),
    "ml": _Refusal(
        "ക്ഷമിക്കണം, മീറ്റിംഗിൽ നിന്ന് എനിക്ക് ഡോക്യുമെന്റ്, ഡെക്ക് അല്ലെങ്കിൽ സ്പ്രെഡ്ഷീറ്റ് "
        "ഉണ്ടാക്കാൻ കഴിയില്ല. അവ {team} മാത്രമേ അവരുടെ CoCall പാനലിൽ നിന്ന് ആവശ്യപ്പെടാൻ കഴിയൂ.",
        "{owner}-ന്റെ ടീമിന്",
        "ഹോസ്റ്റിന്റെ ടീമിന്",
    ),
    "od": _Refusal(
        "କ୍ଷମା କରନ୍ତୁ, ମୁଁ ମିଟିଂରୁ ଡକ୍ୟୁମେଣ୍ଟ, ଡେକ୍ କିମ୍ବା ସ୍ପ୍ରେଡସିଟ୍ ତିଆରି କରିପାରିବି ନାହିଁ। "
        "ସେଗୁଡ଼ିକ କେବଳ {team} ନିଜ CoCall ପ୍ୟାନେଲରୁ ମାଗିପାରିବେ।",
        "{owner}ଙ୍କ ଟିମ୍",
        "ହୋଷ୍ଟଙ୍କ ଟିମ୍",
    ),
}
_ALIASES = {"or": "od"}


def artifact_refusal(owner: str | None, language: str | None = None) -> str:
    """The refusal of an Artifact request made in the meeting, naming the Owner's team, in the
    language of a speech-to-text tag (English for chat, and for any language without one)."""
    tag = language_tag(language)
    primary = tag.split("-")[0].lower() if tag else _ENGLISH
    refusal = _REFUSALS.get(_ALIASES.get(primary, primary), _REFUSALS[_ENGLISH])
    return refusal.said(owner)


USE_THE_CARD = (
    "I can't make documents from here. Open the Artifacts tab on this meeting's page and choose "
    "New: say what it should be, how long, and what to draw on."
)
"""The same request asked in the Panel's Ask, where the Artifacts tab is a click away."""
