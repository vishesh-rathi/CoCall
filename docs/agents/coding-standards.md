# Coding Standards

Strategic, not tactical: every change should leave the design simpler to extend. If a change is quick now but makes the next change harder, it's the wrong change.

## Design

- **Deep modules.** Small interfaces that hide a lot of behaviour. Callers shouldn't need to know how a module works inside, such as how Recall payloads are shaped or how Sarvam paces its connections.
- **One owner per concept.** Each external service has exactly one adapter module, built only in `app.providers` (see `architecture.md`, `providers.md`). No other module imports that service's SDK or parses its payloads.
- **Domain types at the seams.** Modules exchange the types in `app/transcript/model.py` and `app/speech/model.py`, never raw dicts or vendor payloads.
- **Use the glossary's words.** Name things with `GLOSSARY.md` terms (`Utterance`, `Owner`, `Delegate`, `Meeting Transcription`), never their `_Avoid_` synonyms.
- **No speculative generality.** Build what the ticket needs, behind an interface that won't need to change for the next layer.

## Layout

- Backend code lives in `backend/app/`; Frontend code at `frontend/` root (`app/`, `components/`, `hooks/`, `lib/`, `test/`). Neither has a `src/` folder.
- A route module only parses the request, asks a service and shapes the response. Logic it needs that isn't HTTP belongs in the domain module it calls.
- In the frontend, React hooks go in `hooks/`, React-free code in `lib/`.

## Code

- Idiomatic, typed Python 3.13. Pyright strict and ruff must pass with no blanket ignores.
- Small functions with one level of abstraction each. Prefer early returns to nesting. Lint caps cyclomatic complexity: when a function hits the cap, split out a part that has a name of its own, not an arbitrary half.
- Names do the explaining. Write a comment only for a *why* the code can't express, such as an external constraint or a non-obvious trade-off. Keep it to one or two precise lines. No comments that restate the code, no commented-out code, and no TODOs without a ticket reference.
- Async all the way down in I/O paths. Never block the event loop.
- Configuration comes from `app.core.config.Settings` only, and stays a small fixed set. A new setting must be something an operator really varies per deployment; anything else is a named constant in the module that owns it. No `os.environ` reads elsewhere, and no keys in code.
- Validate at every boundary: inbound requests, vendor payloads and model answers are parsed into pydantic models or domain types before use, never read as raw dicts.
- Errors: fail loudly at the boundaries with specific exceptions. Never swallow exceptions silently.
- Logging: `log = logging.getLogger(__name__)` per module; never configure handlers outside `app.core.logs` (see `architecture.md`, Logging).
- Imports are absolute from the package root (`from app.meetings import Meetings`), never relative.
- A frozen tuning dataclass used as a default (`*Timing`, `*Limits`) gets a module-level constant beside it (`DEFAULT_ANSWER_TIMING = AnswerTiming()`), used as the default, rather than a call in the signature.

## Migrations

Written by hand in `backend/migrations/versions/`, never with `--autogenerate`: rows declare only what the code reads, so it would drop every index and constraint they leave out.

## Tests

- Test-driven: write a failing test, make it pass, then refactor.
- Test behaviour through public interfaces, not internals. Fake external services at their adapter boundary (`respx` for HTTP, in-process fakes for websockets).
- Database tests run against real Postgres through `testcontainers`, not SQLite.
- Tests that call real Recall, Sarvam or OpenRouter are marked `@pytest.mark.live` and are deselected by default.

## Checks before a commit

Run `./check.sh` from the repository root: format, lint and complexity, types, import contracts and tests, backend and frontend at once (`backend`/`frontend`/`--fast` to narrow). It is the one list of checks; add a new check there, not here.

## Review

Bugs that types, lint and passing tests let through here before. Look for each when the change touches its area:

- **A vendor's bad answer.** A client turns an unreadable 200 body into its own port's error, like any other failure, and never quotes the body in a log.
- **A read in a React hook.** It drops an answer that a newer request has overtaken, shows a failure instead of loading for ever, and recovers when the next read works.
- **Time in live audio.** Durations come from timestamps, never from counting frames: packets arrive late, in bursts or not at all.
- **Work that outlives its request.** Something owns the task, sees its failure, and ends it with the meeting or the process.
