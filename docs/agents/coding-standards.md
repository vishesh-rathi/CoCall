# Coding Standards

Strategic, not tactical: every change should leave the design simpler to extend. If a change is quick now but makes the next change harder, it's the wrong change.

## Design

- **Deep modules.** Small interfaces that hide a lot of behaviour. Callers shouldn't need to know how a module works inside, such as how Recall payloads are shaped or how Sarvam paces its connections.
- **One owner per concept.** Each external service has exactly one adapter module (see `architecture.md`). No other module imports that service's SDK or parses its payloads.
- **Domain types at the seams.** Modules exchange the types in `cocall/transcript/model.py` and `cocall/speech/model.py`, never raw dicts or vendor payloads.
- **Use the glossary's words.** Name things with `GLOSSARY.md` terms (`Utterance`, `Owner`, `Delegate`, `Clean Export`), never their `_Avoid_` synonyms.
- **No speculative generality.** Build what the ticket needs, behind an interface that won't need to change for the next layer.

## Code

- Idiomatic, typed Python 3.13. Pyright strict and ruff must pass with no blanket ignores.
- Small functions with one level of abstraction each. Prefer early returns to nesting.
- Names do the explaining. Write a comment only for a *why* the code can't express, such as an external constraint or a non-obvious trade-off. Keep it to one or two precise lines. No comments that restate the code, no commented-out code, and no TODOs without a ticket reference.
- Async all the way down in I/O paths. Never block the event loop.
- Configuration comes from `cocall.config.Settings` only. No `os.environ` reads elsewhere, and no hard-coded URLs or keys.
- Errors: fail loudly at the boundaries with specific exceptions. Never swallow exceptions silently.

## Tests

- Test-driven: write a failing test, make it pass, then refactor.
- Test behaviour through public interfaces, not internals. Fake external services at their adapter boundary (`respx` for HTTP, in-process fakes for websockets).
- Database tests run against real Postgres through `testcontainers`, not SQLite.
- Tests that call real Recall, Sarvam or Anthropic are marked `@pytest.mark.live` and are deselected by default.

## Checks before a commit

From `backend/`: `uv run ruff format . && uv run ruff check . && uv run pyright && uv run pytest`
From `panel/`: `npm run lint && npm run typecheck && npm test`
