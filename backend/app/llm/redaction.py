"""Personal identifiers and credentials never reach a model provider (ADR 0017).

`RedactingModel`, `RedactingStreaming` and `RedactingDecisions` sit between the guardrails and
the provider, so they see every request just before it leaves the process. Each request gets its
own `privacy.Redaction`: every part of it goes out with placeholders, and what comes back has
its values restored, as far as the policy lets the audience it is written for read them,
before anyone, the guardrails included, reads it. Detection runs in a worker thread, so a long
Transcript never stalls the event loop that carries live audio, and within a deadline: past it
the request fails (`ModelError`) and nothing is sent.
"""

import logging
import time
from collections import Counter
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from typing import cast

import anyio
import anyio.to_thread
from pydantic import BaseModel

from app.core import tracing
from app.llm.decisions import DecisionModel
from app.llm.model import Model, ModelError, StreamingModel
from app.llm.tracing import noted
from app.privacy import POLICY, Audience, Destination, Kind, Policy, Redaction

log = logging.getLogger(__name__)

REDACTION_DEADLINE_S = 10.0
"""Longest redaction of an answer's or a decision's request: a million characters of fresh
text takes a few seconds."""
SPOKEN_REDACTION_DEADLINE_S = 2.0
"""Longest redaction of a spoken answer's request, which someone in the call is waiting on."""


async def _redacted(
    redaction: Redaction, policy: Policy, deadline: float, what: str, *texts: str
) -> tuple[list[str], Mapping[str, object]]:
    """`texts` redacted in a worker thread, logged, and what the request's generation is to
    note of it (`tracing.noted`); `ModelError` past `deadline` seconds or if detection fails,
    and then nothing is sent. The thread can't be stopped, so it runs on to the end, but what
    it makes is never sent."""
    started = time.perf_counter()
    try:
        with anyio.fail_after(deadline):
            redacted = await anyio.to_thread.run_sync(
                lambda: [redaction.redact(text) for text in texts], abandon_on_cancel=True
            )
    except TimeoutError:
        log.error("Redacting a %s took over %.0f s; it was not sent", what, deadline)
        raise ModelError("Redaction took too long") from None
    except Exception as error:
        # Fails closed (`Check.REDACTION`). Only the type is logged: a detector's message may
        # quote the text it was reading.
        log.error("Redacting a %s failed (%s); it was not sent", what, type(error).__name__)
        raise ModelError("Redaction failed") from None
    ms = round((time.perf_counter() - started) * 1000)
    _log(redaction, what, ms)
    notes = {
        "policy_version": policy.version,
        "redacted": _by_kind(redaction.kinds()),
        "egress_caught": _by_kind(redaction.caught()),
        "redaction_ms": ms,
    }
    return redacted, notes


def _by_kind(kinds: Counter[Kind]) -> dict[str, int]:
    return {kind.value: count for kind, count in kinds.items()}


def _log(redaction: Redaction, what: str, ms: int) -> None:
    if redaction.redacted:
        log.info("Redacted from a %s in %d ms: %s", what, ms, _counted(redaction.kinds()))
    if caught := redaction.caught():
        # Replaced, so nothing leaked; but each is a gap in detection to close.
        log.error(
            "The egress check caught in a %s what detection missed: %s", what, _counted(caught)
        )
        tracing.current().score("guardrail.egress_caught", caught.total())


def _counted(kinds: Counter[Kind]) -> str:
    return ", ".join(f"{count} {kind.value}" for kind, count in kinds.items())


def _restored(value: object, redaction: Redaction, audience: Audience) -> object:
    """`value`, a model answer dumped to plain data, with every string in it restored for
    `audience`."""
    match value:
        case str():
            return redaction.restore(value, audience)
        case list():
            return [_restored(item, redaction, audience) for item in cast(list[object], value)]
        case dict():
            items = cast(dict[str, object], value).items()
            return {key: _restored(item, redaction, audience) for key, item in items}
        case _:
            return value


class RedactingModel:
    """A `Model` whose requests carry placeholders instead of identifiers and credentials, and
    whose answers are restored for `audience`."""

    def __init__(self, model: Model, audience: Audience, policy: Policy = POLICY) -> None:
        self._model = model
        self._audience = audience
        self._policy = policy

    async def answer[T: BaseModel](
        self, *, task: str, system: str, prompt: str, schema: type[T], max_output_tokens: int
    ) -> T:
        redaction = Redaction(policy=self._policy)
        (system, prompt), notes = await _redacted(
            redaction, self._policy, REDACTION_DEADLINE_S, "model request", system, prompt
        )
        with noted(notes):
            answer = await self._model.answer(
                task=task,
                system=system,
                prompt=prompt,
                schema=schema,
                max_output_tokens=max_output_tokens,
            )
        dumped = answer.model_dump(mode="json")
        restored = await anyio.to_thread.run_sync(_restored, dumped, redaction, self._audience)
        return schema.model_validate(restored)


class RedactingStreaming:
    """A `StreamingModel` whose requests carry placeholders; its text comes back restored for
    `audience` a sentence at a time, which is how speech uses it anyway."""

    def __init__(self, model: StreamingModel, audience: Audience, policy: Policy = POLICY) -> None:
        self._model = model
        self._audience = audience
        self._policy = policy

    async def stream(
        self, *, task: str, system: str, prompt: str, max_output_tokens: int
    ) -> AsyncGenerator[str]:
        redaction = Redaction(policy=self._policy)
        (system, prompt), notes = await _redacted(
            redaction, self._policy, SPOKEN_REDACTION_DEADLINE_S, "streamed request", system, prompt
        )
        restorer = redaction.restorer(self._audience)
        # Or the first sentence restored would read the whole prompt on the event loop.
        await anyio.to_thread.run_sync(redaction.prepare_to_restore)
        chunks = self._model.stream(
            task=task, system=system, prompt=prompt, max_output_tokens=max_output_tokens
        )
        async with aclosing(chunks):
            # The model's generation starts with the first chunk asked for.
            with noted(notes):
                first = await anext(chunks, None)
            if first is not None:
                if ready := restorer.feed(first):
                    yield ready
                async for chunk in chunks:
                    if ready := restorer.feed(chunk):
                        yield ready
            if rest := restorer.flush():
                yield rest


class RedactingDecisions:
    """A `DecisionModel` whose requests carry placeholders in every part: the state, the
    instructions and the criteria. Only probabilities come back, so there is nothing to
    restore."""

    def __init__(self, decisions: DecisionModel, policy: Policy = POLICY) -> None:
        self._decisions = decisions
        self._policy = policy

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        redaction = Redaction(policy=self._policy, destination=Destination.DECISION)
        (state, instructions, true, false), notes = await _redacted(
            redaction,
            self._policy,
            REDACTION_DEADLINE_S,
            "decision",
            state,
            instructions,
            true,
            false,
        )
        with noted(notes):
            return await self._decisions.probability(
                task=task, state=state, instructions=instructions, true=true, false=false
            )

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        redaction = Redaction(policy=self._policy, destination=Destination.DECISION)
        names = list(criteria)
        (state, instructions, *described), notes = await _redacted(
            redaction,
            self._policy,
            REDACTION_DEADLINE_S,
            "decision",
            state,
            instructions,
            *(criteria[name] for name in names),
        )
        with noted(notes):
            return await self._decisions.choice(
                task=task,
                state=state,
                instructions=instructions,
                criteria=dict(zip(names, described, strict=True)),
            )
