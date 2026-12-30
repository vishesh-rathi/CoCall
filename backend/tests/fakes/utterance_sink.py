"""`UtteranceSink`, keeping every Utterance it is given."""

from dataclasses import dataclass, field

from app.transcript.model import Utterance


@dataclass
class ListSink:
    utterances: list[Utterance] = field(default_factory=list[Utterance])

    async def accept(self, utterance: Utterance) -> None:
        self.utterances.append(utterance)
