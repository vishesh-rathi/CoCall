"""What the Agent says that isn't an answer, kept ready as audio per language (ADR 0015, 0016):
an apology when it can't answer, "Let me look that up online." when an answer searches the web
first, and, after the meeting's first answer, the reminder that it is an AI and can be wrong.
There is no "One moment" filler before answers: said before every reply, it grated.

They're synthesised once per process and language, the first time that language may need them,
so a lookup is announced at once, and the apology still plays when Bulbul is failing.
The non-English wordings are best efforts, to be checked by native speakers. They end in a full
stop, never "…": Bulbul makes a trailing ellipsis sound choppy. Each clip is trimmed of the
silence around it and faded in and out, so it starts and ends without a click.
"""

import logging
import sys
from array import array
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import anyio
import anyio.abc

from app.transcript.model import indian_language

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Wording:
    apology: str
    searching: str
    disclaimer: str


_ENGLISH = "en-IN"
WORDINGS: dict[str, _Wording] = {
    "en-IN": _Wording(
        "Sorry, I couldn't answer that just now.",
        "Let me look that up online.",
        "Just so you know, I'm an AI and can get things wrong, so please check anything "
        "important against the source.",
    ),
    "hi-IN": _Wording(
        "माफ़ कीजिए, अभी इसका जवाब नहीं मिल सका।",
        "एक मिनट, ऑनलाइन देख लेते हैं।",
        "एक बात ध्यान रखें, मैं एआई हूँ और मुझसे गलती हो सकती है, इसलिए ज़रूरी बातें ख़ुद जाँच लें।",
    ),
    "bn-IN": _Wording(
        "দুঃখিত, এখন এর উত্তর দেওয়া গেল না।",
        "এক মিনিট, অনলাইনে দেখে নিই।",
        "মনে রাখবেন, আমি একটি এআই, ভুল হতে পারে, তাই জরুরি বিষয়গুলো নিজে যাচাই করে নিন।",
    ),
    "gu-IN": _Wording(
        "માફ કરશો, અત્યારે આનો જવાબ મળી શક્યો નથી.",
        "એક મિનિટ, ઓનલાઇન જોઈ લઈએ.",
        "ધ્યાન રાખજો, હું એઆઈ છું અને મારી ભૂલ થઈ શકે છે, તેથી મહત્વની વાતો જાતે ચકાસી લેજો.",
    ),
    "kn-IN": _Wording(
        "ಕ್ಷಮಿಸಿ, ಈಗ ಇದಕ್ಕೆ ಉತ್ತರ ಸಿಗಲಿಲ್ಲ.",
        "ಒಂದು ನಿಮಿಷ, ಆನ್‌ಲೈನ್‌ನಲ್ಲಿ ನೋಡೋಣ.",
        "ಗಮನಿಸಿ, ನಾನು ಎಐ, ನನ್ನಿಂದ ತಪ್ಪಾಗಬಹುದು, ಹಾಗಾಗಿ ಮುಖ್ಯ ವಿಷಯಗಳನ್ನು ನೀವೇ ಪರಿಶೀಲಿಸಿ.",
    ),
    "mr-IN": _Wording(
        "माफ करा, आत्ता याचं उत्तर मिळू शकलं नाही.",
        "एक मिनिट, ऑनलाइन पाहूया.",
        "लक्षात ठेवा, मी एआय आहे आणि माझ्याकडून चूक होऊ शकते, म्हणून महत्त्वाच्या गोष्टी स्वतः तपासून घ्या.",
    ),
    "pa-IN": _Wording(
        "ਮਾਫ਼ ਕਰਨਾ, ਹੁਣੇ ਇਸਦਾ ਜਵਾਬ ਨਹੀਂ ਮਿਲ ਸਕਿਆ।",
        "ਇੱਕ ਮਿੰਟ, ਔਨਲਾਈਨ ਦੇਖ ਲੈਂਦੇ ਹਾਂ।",
        "ਧਿਆਨ ਰੱਖਣਾ, ਮੈਂ ਏਆਈ ਹਾਂ ਅਤੇ ਮੇਰੇ ਤੋਂ ਗਲਤੀ ਹੋ ਸਕਦੀ ਹੈ, ਇਸ ਲਈ ਜ਼ਰੂਰੀ ਗੱਲਾਂ ਆਪ ਜਾਂਚ ਲਓ।",
    ),
    "ta-IN": _Wording(
        "மன்னிக்கவும், இப்போது இதற்குப் பதில் கிடைக்கவில்லை.",
        "ஒரு நிமிடம், ஆன்லைனில் பார்க்கலாம்.",
        "கவனியுங்கள், நான் ஒரு ஏஐ, தவறு நேரலாம், அதனால் முக்கியமானவற்றை நீங்களே சரிபார்த்துக் கொள்ளுங்கள்.",
    ),
    "te-IN": _Wording(
        "క్షమించండి, ఇప్పుడు దీనికి సమాధానం దొరకలేదు.",
        "ఒక్క నిమిషం, ఆన్‌లైన్‌లో చూద్దాం.",
        "గమనించండి, నేను ఏఐని, నా వల్ల పొరపాటు జరగవచ్చు, కాబట్టి ముఖ్యమైనవి మీరే సరిచూసుకోండి.",
    ),
    "ml-IN": _Wording(
        "ക്ഷമിക്കണം, ഇപ്പോൾ ഇതിന് മറുപടി കിട്ടിയില്ല.",
        "ഒരു മിനിറ്റ്, ഓൺലൈനിൽ നോക്കാം.",
        "ശ്രദ്ധിക്കുക, ഞാൻ ഒരു എഐ ആണ്, തെറ്റ് പറ്റാം, അതിനാൽ പ്രധാന കാര്യങ്ങൾ സ്വയം ഉറപ്പാക്കുക.",
    ),
    "od-IN": _Wording(
        "କ୍ଷମା କରନ୍ତୁ, ଏବେ ଏହାର ଉତ୍ତର ମିଳିପାରିଲା ନାହିଁ।",
        "ଗୋଟିଏ ମିନିଟ୍, ଅନଲାଇନରେ ଦେଖିବା।",
        "ଧ୍ୟାନ ଦିଅନ୍ତୁ, ମୁଁ ଜଣେ ଏଆଇ, ଭୁଲ ହୋଇପାରେ, ତେଣୁ ଜରୁରୀ କଥା ନିଜେ ଯାଞ୍ଚ କରିନିଅନ୍ତୁ।",
    ),
}


def phrase_language(language: str | None) -> str:
    """The wording's language for a speech-to-text tag; English for any other."""
    code = indian_language(language)
    return code if code in WORDINGS else _ENGLISH


_EDGE_LEVEL = 0.01
"""Below this share of the clip's peak, a sample at either end counts as silence."""
_EDGE_MARGIN = 320
"""Samples (20 ms) of the quiet edges kept, so a soft onset or tail isn't clipped."""
_FADE_IN = 128
"""Samples (8 ms)."""
_FADE_OUT = 640
"""Samples (40 ms)."""


def shaped(pcm: bytes) -> bytes:
    """A phrase's 16-bit mono PCM trimmed of the silence around it and faded in and out."""
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return b""
    level = max(abs(s) for s in samples) * _EDGE_LEVEL
    loud = [i for i, s in enumerate(samples) if abs(s) > level]
    if not loud:
        return b""
    start = max(loud[0] - _EDGE_MARGIN, 0)
    end = min(loud[-1] + 1 + _EDGE_MARGIN, len(samples))
    clip = samples[start:end]
    fade_in, fade_out = min(_FADE_IN, len(clip)), min(_FADE_OUT, len(clip))
    for i in range(fade_in):
        clip[i] = round(clip[i] * i / fade_in)
    for i in range(fade_out):
        at = len(clip) - 1 - i
        clip[at] = round(clip[at] * i / fade_out)
    if sys.byteorder == "big":
        clip.byteswap()
    return clip.tobytes()


type Synthesize = Callable[[str, str], Awaitable[bytes]]
"""(language, text) to 16 kHz PCM: `sarvam.tts.TtsPool.synthesize`."""


class Phrases:
    def __init__(self, synthesize: Synthesize, background: anyio.abc.TaskGroup) -> None:
        """Synthesis runs in `background`, and ends with it."""
        self._synthesize = synthesize
        self._background = background
        self._apologies: dict[str, bytes] = {}
        self._searching: dict[str, bytes] = {}
        self._disclaimers: dict[str, bytes] = {}
        self._preparing: dict[str, anyio.Event] = {}

    def prepare(self, language: str | None) -> None:
        """Start synthesising the language's phrases unless they are ready or on their way."""
        code = phrase_language(language)
        if code in self._apologies or code in self._preparing:
            return
        self._preparing[code] = anyio.Event()
        self._background.start_soon(self._prepare, code)

    async def ready(self, language: str | None) -> None:
        """Wait for the language's phrases, if they are being prepared."""
        prepared = self._preparing.get(phrase_language(language))
        if prepared is not None:
            await prepared.wait()

    def searching(self, language: str | None) -> bytes | None:
        return self._searching.get(phrase_language(language))

    def disclaimer(self, language: str | None) -> bytes | None:
        return self._disclaimers.get(phrase_language(language))

    def apology(self, language: str | None) -> bytes | None:
        code = phrase_language(language)
        return self._apologies.get(code) or self._apologies.get(_ENGLISH)

    async def _prepare(self, code: str) -> None:
        try:
            await self._prepared(code)
        finally:
            self._preparing.pop(code).set()

    async def _prepared(self, code: str) -> None:
        wording = WORDINGS[code]
        try:
            apology = await self._synthesize(code, wording.apology)
            searching = await self._synthesize(code, wording.searching)
            disclaimer = await self._synthesize(code, wording.disclaimer)
        except Exception:
            # Without them the Agent is only quieter: failures go to chat alone.
            log.warning("Couldn't prepare the spoken phrases for %s", code, exc_info=True)
            return
        self._apologies[code] = shaped(apology)
        self._searching[code], self._disclaimers[code] = shaped(searching), shaped(disclaimer)
        log.info("Spoken phrases ready for %s", code)
