# Neon for the dev and production database

Status: ready-for-human
Layer: Infra

## What

Move the application database from Postgres in Docker to Neon (ADR 0013). Neon has no Mumbai region, so the project lives in `ap-southeast-1` (Singapore). Each developer works on their own Neon branch; production is the main branch.

- `dev.sh` stops starting Postgres through Docker Compose and checking for `docker`. It still applies migrations, against `DATABASE_URL`.
- `.env.example` documents a Neon connection string for `postgresql+asyncpg` (with `ssl=require`), and says to use your own branch, never production's.
- `docker-compose.yml` goes if nothing else uses it.
- Tests are unchanged: they keep their throwaway testcontainers Postgres, so they stay fast and offline.

**Code changes: done (2026-12-01).** `dev.sh` no longer needs Docker. `docker-compose.yml` is deleted. `.env.example` explains the Neon URL. The engine uses `pool_pre_ping`, so a connection Neon dropped while asleep is replaced instead of failing the request.

**Human part, in the Neon console:**

1. **Create the project:**
   - Name `CoCall`, region AWS Asia Pacific 1 (Singapore).
   - Postgres database on, name `cocall`.
   - **Postgres 17,** the version the tests' testcontainers image uses. Choose 18 only if `backend/tests/conftest.py` moves to `postgres:18-alpine` too.
   - Leave Object storage, Functions, AI gateway and Realtime off. S3, OpenRouter and the backend's websocket already do these jobs.
2. **Branches:** the default branch, `production`, is production. Create `dev-<your name>` from it with auto-delete **Never** and "Branch data and schema" (production is empty; schema-only would leave `alembic_version` empty and break migrations). Once production holds real meetings, never copy its data into dev.
3. **Connection string:**
   - Copy your dev branch's **direct** connection string (pooling off, no `-pooler` in the host).
   - Change `postgresql://` to `postgresql+asyncpg://`.
   - Replace `?sslmode=require&channel_binding=require` with `?ssl=require`.
   - Put the result in `.env` as `DATABASE_URL`.
4. Run `./dev.sh`.

## Acceptance

- [ ] `./dev.sh` starts everything against a Neon branch, with Docker not running.
- [ ] Migrations apply cleanly to a fresh Neon branch.
- [ ] The backend's first request after Neon has slept (5 minutes idle) succeeds, only slower.
- [x] The test suite still passes with no Neon access.
- [x] `CLAUDE.md`'s "Run locally" line and the dev.sh summary no longer mention local Postgres.

## Comments

**2026-12-01: implemented**

The Neon project and dev branch were set up by the user on 2026-12-01; code changes were done earlier the same day. The three unticked checks need a real run of `./dev.sh` against the branch.
