import json
import re
from collections.abc import Callable
from typing import Any

FILLERS = re.compile(r"\b(?:um+|uh+|matlab|you know),?\s*", re.IGNORECASE)


def drop_fillers(text: str) -> str:
    return FILLERS.sub("", text).strip()


class FakeCleaningModel:
    """Stands in for the model: answers the Clean Export prompt's JSON turns with `clean` applied.

    It reads the turns as the last JSON array in the prompt, as a real model would read them.
    """

    def __init__(
        self,
        clean: Callable[[str], str] = drop_fillers,
        translate: Callable[[str], str] = lambda text: f"EN: {text}",
    ) -> None:
        self.clean = clean
        self.translate = translate
        self.prompts: list[str] = []
        self.max_output_tokens: list[int] = []

    async def complete(self, *, system: str, prompt: str, max_output_tokens: int) -> str:
        self.prompts.append(prompt)
        self.max_output_tokens.append(max_output_tokens)
        wants_translation = "translation" in system
        answer: list[dict[str, Any]] = []
        for turn in turns_in(prompt):
            cleaned: dict[str, Any] = {"index": turn["index"], "text": self.clean(turn["text"])}
            if wants_translation:
                cleaned["translation"] = self.translate(cleaned["text"])
            answer.append(cleaned)
        return json.dumps(answer)


def turns_in(prompt: str) -> list[dict[str, Any]]:
    return json.loads(prompt[prompt.rindex("\n[") :])
