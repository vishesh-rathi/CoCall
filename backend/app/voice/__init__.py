"""Voice (ADR 0015): the Wake Phrase, spoken answers, and the Output Media page they play
through, behind `Voice`."""

from app.voice.addressing import AddressJudge
from app.voice.answering import AnswerTiming, Synthesis
from app.voice.listening import Listening, VoiceInvocation, VoiceListening, VoiceTiming
from app.voice.page import VoiceState, page_html
from app.voice.service import Voice

__all__ = [
    "AddressJudge",
    "AnswerTiming",
    "Listening",
    "Synthesis",
    "Voice",
    "VoiceInvocation",
    "VoiceListening",
    "VoiceState",
    "VoiceTiming",
    "page_html",
]
