import json
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

FILLERS = re.compile(r"\b(?:um+|uh+|matlab|you know),?\s*", re.IGNORECASE)


def drop_fillers(text: str) -> str:
    return FILLERS.sub("", text).strip()


class FakeCleaningModel:
    """Stands in for the model: answers each Utterance in the prompt with `clean` applied.

    It reads the Utterances as the last JSON array in the prompt, as a real model would.
    """

    def __init__(
        self,
        clean: Callable[[str], str] = drop_fillers,
        translate: Callable[[str], str] = lambda text: f"EN: {text}",
    ) -> None:
        self.clean = clean
        self.translate = translate
        self.prompts: list[str] = []

    async def answer[T: BaseModel](
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        schema: type[T],
        max_output_tokens: int,
        context: str | None = None,
    ) -> T:
        self.prompts.append(prompt)
        wants_translation = "English translation" in system
        entries: list[dict[str, Any]] = []
        for utterance in utterances_in(prompt):
            texts = [self.clean(text) for text in utterance["texts"]]
            translation = self.translate(texts[0]) if wants_translation else None
            entries.append(
                {"index": utterance["index"], "texts": texts, "translation": translation}
            )
        return schema.model_validate({"entries": entries})


def utterances_in(prompt: str) -> list[dict[str, Any]]:
    return json.loads(prompt[prompt.rindex("\n[") :])
