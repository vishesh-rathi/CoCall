"""Giving way when someone speaks over the Agent (ADR 0015, ticket 35).

Heard from `speech`'s runs of voice (`VoicedFor`), per named participant, never the Agent:

- **Duck.** A run past `duck_after` while the Agent plays lowers its volume; a run that ends
  before `pause_after` (a cough, a door) lifts it again, with no other effect.
- **Pause.** A run past `pause_after` pauses it: the page fades out and keeps what it has.
- **Decide** by their words, not by how long the sound went on: noise is no one's words. Once
  every interrupter has paused, only noise or a backchannel ("haan", "ok", "ஆமா"…, at most
  `backchannel_max` long) lets the Agent resume from the start of its sentence once the floor is
  free; anything else, a stop request ("ruko", "bas", "thank you"…), a new question or plain
  speech, stops it for good, quietly. It is silent meanwhile.

`Interruption` decides and returns the page controls to send at once; resuming waits for the
floor, so its caller resumes (`resumed`). It keeps no time of its own.
"""

import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum, StrEnum, auto

from app.speech.model import (
    BACKCHANNEL_MAX,
    DUCK_AFTER,
    PAUSE_AFTER,
    NoWordsHeard,
    SpeakingBegan,
    SpeakingPaused,
    SpeechHeard,
    VoicedFor,
    VoiceSignal,
)
from app.transcript.agent_name import normalised
from app.voice.page import Control
from app.voice.wake import addressed


def _words(text: str) -> list[str]:
    """Normalised words without punctuation (`।` included)."""
    return "".join(
        " " if unicodedata.category(c).startswith("P") else c for c in normalised(text)
    ).split()


def _vocabulary(*phrases: str) -> frozenset[tuple[str, ...]]:
    return frozenset(tuple(_words(phrase)) for phrase in phrases)


_BACKCHANNELS = frozenset(
    word
    for phrase in {
        # English, and Indian English as Sarvam writes it
        "yes", "yeah", "yep", "ya", "yah", "ok", "okay", "okey", "right", "hmm", "hm", "mm",
        "mhm", "mmhmm", "uh huh", "uhhuh", "sure", "achha", "accha", "acha", "haan", "han",
        "haa", "ha", "ji", "theek", "thik", "hai", "ho", "sari", "seri", "aama", "hau",
        # Devanagari (Hindi, Marathi)
        "हाँ", "हां", "हा", "हम्म", "हम", "अच्छा", "ठीक", "है", "जी", "ओके", "हो", "बरं", "आहे",
        # Bengali
        "হ্যাঁ", "হ্যা", "হুম", "আচ্ছা", "ঠিক", "আছে", "ওকে",
        # Tamil
        "ஆமா", "ஆமாம்", "சரி", "ம்ம்", "ம்", "ஓகே",
        # Telugu
        "అవును", "సరే", "హా", "ఊ", "ఓకే",
        # Kannada
        "ಹೌದು", "ಸರಿ", "ಹಾ", "ಓಕೆ",
        # Malayalam
        "അതെ", "ശരി", "ഉം", "ഓക്കേ",
        # Gujarati
        "હા", "બરાબર", "સારું", "ઠીક", "છે", "ઓકે",
        # Gurmukhi
        "ਹਾਂ", "ਠੀਕ", "ਹੈ", "ਅੱਛਾ", "ਜੀ",
        # Odia
        "ହଁ", "ଠିକ", "ଅଛି", "ହଉ",
    }
    for word in _words(phrase)
)  # fmt: skip
"""Words that only say "go on"; a backchannel is made of these alone."""

_THANKS = _vocabulary(
    "thanks", "thank you", "got it", "dhanyavaad", "shukriya", "धन्यवाद", "शुक्रिया",
    "ধন্যবাদ", "நன்றி", "ధన్యవాదాలు", "ಧನ್ಯವಾದ", "നന്ദി", "આભાર", "ਧੰਨਵਾਦ", "ଧନ୍ୟବାଦ",
)  # fmt: skip
"""Said over an answer, enough of it; said before one, only politeness."""

_HALTS = _vocabulary(
    # English
    "stop", "wait", "hold on", "enough", "thats enough", "that's enough",
    "never mind", "nevermind", "shut up", "be quiet", "quiet",
    # Hindi and Hinglish, in either script
    "ruko", "ruk", "ruk jao", "rukiye", "bas", "bas karo", "rehne do", "rahne do", "chup",
    "chup karo",
    "रुको", "रुक", "रुक जाओ", "रुकिए", "बस", "बस करो", "रहने दो", "चुप", "चुप करो",
    # Marathi
    "थांब", "थांबा", "पुरे",
    # Bengali
    "থামো", "থামুন", "ব্যস", "চুপ",
    # Tamil
    "நிறுத்து", "நிறுத்துங்க", "போதும்",
    # Telugu
    "ఆపు", "ఆపండి", "చాలు",
    # Kannada
    "ನಿಲ್ಲಿಸು", "ನಿಲ್ಲಿಸಿ", "ಸಾಕು",
    # Malayalam
    "നിർത്തൂ", "നിർത്ത്", "മതി",
    # Gujarati
    "રોકો", "બસ",
    # Gurmukhi
    "ਰੁਕੋ", "ਬੱਸ", "ਬਸ",
    # Odia
    "ରୁହ", "ରୁହନ୍ତୁ", "ବାସ୍", "ବସ",
)  # fmt: skip
_STOPS = _HALTS | _THANKS
_POLITE = _vocabulary("please", "plz", "now", "ab", "अब", "ji", "जी", "cocall", "hey")
_LONGEST_PHRASE = max(len(p) for p in _STOPS | _POLITE)


def is_backchannel(text: str) -> bool:
    """Only words that say "go on" (or nothing at all)."""
    return all(word in _BACKCHANNELS for word in _words(text))


def is_stop_request(text: str) -> bool:
    """Asks the Agent to stop and nothing else: "stop", "ok ruko", "bas, thank you"."""
    return bool(_stops_in(text))


def takes_question_back(text: str) -> bool:
    """A stop request that calls off a question not answered yet: "never mind", "ruko", but not a
    bare "thank you", which people say on asking."""
    return bool(_stops_in(text) & _HALTS)


def _stops_in(text: str) -> frozenset[tuple[str, ...]]:
    """The stop phrases `text` is made of, politeness aside; none if it says anything else."""
    words = _words(text)
    at, stops = 0, set[tuple[str, ...]]()
    while at < len(words):
        for length in range(min(_LONGEST_PHRASE, len(words) - at), 0, -1):
            phrase = tuple(words[at : at + length])
            if (
                phrase in _STOPS
                or phrase in _POLITE
                or (length == 1 and phrase[0] in _BACKCHANNELS)
            ):
                if phrase in _STOPS:
                    stops.add(phrase)
                at += length
                break
        else:
            return frozenset()
    return frozenset(stops)


@dataclass(frozen=True, slots=True)
class InterruptionTiming:
    """The marks are those `speech` tells runs of voice at (`VoicedFor`)."""

    duck_after: timedelta = DUCK_AFTER
    pause_after: timedelta = PAUSE_AFTER
    backchannel_max: timedelta = BACKCHANNEL_MAX
    decide_within_s: float = 4.0
    """Paused this long with no decision, the Agent stops: it never talks back by default."""

    def __post_init__(self) -> None:
        if not self.duck_after < self.pause_after < self.backchannel_max:
            raise ValueError("Need duck_after < pause_after < backchannel_max")


DEFAULT_INTERRUPTION_TIMING = InterruptionTiming()


class Phase(Enum):
    PLAYING = auto()
    DUCKED = auto()
    PAUSED = auto()
    RESUMING = auto()
    """Every interrupter said only a backchannel: resume once the floor is free."""
    STOPPED = auto()


class StopReason(StrEnum):
    STOP_REQUEST = "stop request"
    NEW_QUESTION = "new question"
    SPEECH = "speech"
    TOO_LONG = "speech too long for a backchannel"
    UNDECIDED = "no decision in time"
    FLOOR_TAKEN = "the floor didn't come back"
    MUTED = "muted"
    MEETING_OVER = "the meeting is over"
    WITHDRAWN = "the question was taken back or went on"


@dataclass(slots=True)
class _Interrupter:
    since: datetime
    text: list[str] = field(default_factory=list[str])
    paused: bool = False


class Interruption:
    """One answer's playback as people speak over it."""

    def __init__(self, timing: InterruptionTiming) -> None:
        self._timing = timing
        self.phase = Phase.PLAYING
        self.reason: StopReason | None = None
        self.resumes = 0
        self.first_voiced_at: datetime | None = None
        """When the first interrupter's voice began, on the bridge's clock."""
        self.voiced_before_pause: timedelta | None = None
        """How long the first interrupter had spoken when the Agent was paused."""
        self._ducking: set[str] = set()
        self._interrupters: dict[str, _Interrupter] = {}

    def spoke_over(self, key: str) -> bool:
        """Whether this participant's voice was among what last silenced it."""
        return key in self._interrupters

    @property
    def interrupted(self) -> bool:
        """It paused at least once."""
        return self.first_voiced_at is not None

    def hear(self, signal: VoiceSignal) -> list[Control]:
        """What the page must do now."""
        if self.phase is Phase.STOPPED:
            return []
        key = signal.participant.key
        match signal:
            case VoicedFor():
                return self._voiced(key, signal)
            case SpeechHeard():
                return self._heard(key, signal)
            case NoWordsHeard():
                return []
            case SpeakingPaused():
                return self._paused(key, signal)
            case SpeakingBegan():
                return self._began(key, signal)

    def resumed(self) -> list[Control]:
        """The floor is free after a backchannel: go on from the start of the sentence."""
        if self.phase is not Phase.RESUMING:
            return []
        self.phase = Phase.PLAYING
        self.resumes += 1
        self._interrupters.clear()
        self._ducking.clear()
        return [Control.RESUME]

    def stop(self, reason: StopReason) -> list[Control]:
        if self.phase is Phase.STOPPED:
            return []
        self.phase, self.reason = Phase.STOPPED, reason
        return [Control.STOP]

    def _voiced(self, key: str, run: VoicedFor) -> list[Control]:
        t = self._timing
        if run.over:
            self._ducking.discard(key)
            if self.phase is Phase.DUCKED and not self._ducking:
                self.phase = Phase.PLAYING
                return [Control.UNDUCK]
            return []
        if run.voiced >= t.pause_after:
            # However long: whether it is speech or noise, only its text tells.
            self._ducking.discard(key)
            interrupter = self._interrupters.get(key)
            if interrupter is None or interrupter.paused:
                self._interrupters[key] = _Interrupter(run.since)
            if self.first_voiced_at is None:
                self.first_voiced_at, self.voiced_before_pause = run.since, run.voiced
            was = self.phase
            self.phase = Phase.PAUSED
            return [Control.PAUSE] if was in (Phase.PLAYING, Phase.DUCKED) else []
        if run.voiced >= t.duck_after and self.phase in (Phase.PLAYING, Phase.DUCKED):
            self._ducking.add(key)
            if self.phase is Phase.PLAYING:
                self.phase = Phase.DUCKED
                return [Control.DUCK]
        return []

    def _heard(self, key: str, heard: SpeechHeard) -> list[Control]:
        interrupter = self._interrupters.get(key)
        if interrupter is None or heard.ended_at <= interrupter.since:
            return []
        interrupter.text.append(heard.text)
        said = " ".join(interrupter.text)
        if not is_backchannel(said):
            return self.stop(_why(said))
        if heard.ended_at - interrupter.since > self._timing.backchannel_max:
            return self.stop(StopReason.TOO_LONG)
        return []

    def _paused(self, key: str, paused: SpeakingPaused) -> list[Control]:
        interrupter = self._interrupters.get(key)
        if interrupter is None or paused.at < interrupter.since:
            return []
        interrupter.paused = True
        if self.phase is Phase.PAUSED and all(i.paused for i in self._interrupters.values()):
            self.phase = Phase.RESUMING
        return []

    def _began(self, key: str, began: SpeakingBegan) -> list[Control]:
        interrupter = self._interrupters.get(key)
        if interrupter is not None and interrupter.paused and began.at >= interrupter.since:
            # They carry on after a backchannel: wait for what they say next.
            interrupter.paused = False
            if self.phase is Phase.RESUMING:
                self.phase = Phase.PAUSED
        return []


def _why(said: str) -> StopReason:
    if is_stop_request(said):
        return StopReason.STOP_REQUEST
    if addressed(said) is not None:
        return StopReason.NEW_QUESTION
    return StopReason.SPEECH
