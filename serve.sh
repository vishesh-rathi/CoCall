#!/usr/bin/env bash
# Starts the CoCall backend in production: migrations, then uvicorn as the one process it must be.
# Configuration comes from the environment (see .env.example); APP_ENV unset means production.
# The frontend is built and served on its own. Locally, use ./dev.sh instead.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8000}"

fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }

command -v uv >/dev/null || fail "uv is not installed"

cd "$ROOT/backend"
# As the app reads it (environment, then .env): development turns off production's safety checks.
app_env="$(uv run --frozen --no-dev python -c 'from app.core.config import get_settings; print(get_settings().app_env)')"
[[ "$app_env" != "development" ]] || fail "APP_ENV is development (environment or .env): use ./dev.sh locally"
uv run --frozen --no-dev alembic upgrade head

# One worker: live Transcripts, voice state, mutes in effect and rate limits are held in this
# process, so a second one refuses to start (core.db.the_only_backend). No websocket message
# CoCall accepts comes near 1 MB; uvicorn's default allows 16 MB. exec, so the host's stop signal
# reaches uvicorn and the meeting state shuts down cleanly.
exec uv run --frozen --no-dev uvicorn --factory app.main:serve \
  --host "$HOST" --port "$PORT" \
  --workers 1 \
  --ws-max-size 1048576 \
  --timeout-graceful-shutdown 30
