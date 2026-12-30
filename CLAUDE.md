## Agent skills

### Issue tracker

Issues are tracked as local markdown files under `.scratch/<feature>/` in this repo. See `docs/agents/issue-tracker.md`.

### Triage labels

Default triage vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Engineering

- Coding standards: `docs/agents/coding-standards.md`
- Where code lives and which way dependencies point: `docs/agents/architecture.md`; how each area works at run time: `docs/agents/flows/`
- Switching a provider (models, speech, bridge, retrieval, search, sign-in): `docs/agents/providers.md`
- Current spec and tickets: `.scratch/mvp/`
- Check everything before calling work done: `./check.sh` (needs Docker; format, lint, types, import contracts, tests; `backend`/`frontend`/`--fast` to narrow)
- Run locally: `./dev.sh` (migrations against your Neon branch, ngrok tunnel, backend, frontend; logs in `logs/`: `backend.log`, `frontend.log`, `ngrok.log`)
- Run in production: `./serve.sh` (backend only: migrations, then one uvicorn worker with the 1 MB websocket limit; configuration from the environment)
