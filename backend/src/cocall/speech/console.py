from cocall.transcript.model import Utterance


class ConsoleSink:
    """Development sink: prints each Utterance as it is finalized."""

    async def accept(self, utterance: Utterance) -> None:
        stamp = utterance.started_at.strftime("%H:%M:%S")
        language = utterance.language or "?"
        print(f"[{stamp}] {utterance.participant.name} ({language}): {utterance.text}")
