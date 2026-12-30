#!/usr/bin/env bash
# Starts CoCall locally: migrations against your Neon branch (DATABASE_URL in .env), an ngrok tunnel to the backend, the backend, the frontend.
# Ctrl-C stops everything this script started. Every log goes to logs/: backend, frontend, ngrok.
set -euo pipefail

BACKEND_PORT=8000
FRONTEND_PORT=3000
NGROK_API=http://127.0.0.1:4040/api/tunnels

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOGS="$ROOT/logs"
PIDS=()

step() { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31mError:\033[0m %s\n' "$*" >&2; exit 1; }

stop_all() {
  trap - EXIT INT TERM
  step "Stopping"
  for pid in ${PIDS[@]+"${PIDS[@]}"}; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap stop_all EXIT INT TERM

start() {
  local name=$1
  shift
  # Appended, not truncated: the backend writes the same file through its own rotating handler.
  "$@" >>"$LOGS/$name.log" 2>&1 &
  PIDS+=("$!")
}

# An optional third check, true once it has failed for good, stops the wait early.
wait_for() {
  local what=$1 check=$2 gave_up=${3:-false}
  for _ in $(seq 1 60); do
    if eval "$check" >/dev/null 2>&1; then return 0; fi
    if eval "$gave_up"; then fail "$what failed to start; see $LOGS/"; fi
    sleep 1
  done
  fail "$what didn't come up in 60 s; see $LOGS/"
}

step "Checking prerequisites"
for tool in uv npm ngrok curl; do
  command -v "$tool" >/dev/null || fail "$tool is not installed"
done
[[ -f "$ROOT/.env" ]] || fail "No .env: copy .env.example to .env and fill in your keys"
for port in "$BACKEND_PORT" "$FRONTEND_PORT" 4040; do
  ! lsof -ti "tcp:$port" -sTCP:LISTEN >/dev/null || fail "Port $port is already in use"
done
mkdir -p "$LOGS"
# The backend's own entries and whatever its process prints (reloads, crashes) share one file.
export LOG_FILE="$LOGS/backend.log"

step "Installing dependencies"
(cd "$ROOT/backend" && uv sync --quiet)
(cd "$ROOT/frontend" && npm install --silent --no-fund --no-audit)

step "Applying database migrations to DATABASE_URL (your Neon branch; it may take a few seconds to wake)"
# Retried: a sleeping branch, or a home router's DNS that drops some lookups of Neon's host,
# fails the first try now and then. Only the last try's traceback is shown.
migrate() { (cd "$ROOT/backend" && uv run alembic upgrade head); }
for attempt in 1 2 3 4 5; do
  if output=$(migrate 2>&1); then
    printf '%s\n' "$output" | grep -v '^INFO' || true
    break
  fi
  if ((attempt == 5)); then
    printf '%s\n' "$output" >&2
    fail "Migrations failed 5 times. If it says 'nodename nor servname', your network's DNS can't find the Neon host: try again, or use 1.1.1.1 as your DNS"
  fi
  echo "    Couldn't reach the database (try $attempt of 5): $(printf '%s\n' "$output" | tail -1 | cut -c1-120). Retrying in 3 s…"
  sleep 3
done

step "Opening an ngrok tunnel to port $BACKEND_PORT"
start ngrok ngrok http "$BACKEND_PORT" --log stdout
# ngrok's local API answers before the tunnel is established, with an empty list: wait for the https tunnel itself.
ngrok_https_url() {
  curl -sf "$NGROK_API" | uv run --directory "$ROOT/backend" python -c \
    'import json, sys; url = next((t["public_url"] for t in json.load(sys.stdin)["tunnels"] if t["public_url"].startswith("https://")), None); sys.exit(1) if url is None else print(url)'
}
wait_for "The ngrok tunnel (is its authtoken set? ngrok config add-authtoken ...)" ngrok_https_url
PUBLIC_BASE_URL="$(ngrok_https_url)"
export PUBLIC_BASE_URL

step "Starting the backend on port $BACKEND_PORT"
# The reloader's own few lines (watching, reloading) are formatted like the app's entries; the
# app itself writes straight to LOG_FILE and prints nothing.
backend_log_from=$(($(wc -l <"$LOGS/backend.log" 2>/dev/null || echo 0) + 1))
# If the app's startup fails, the reloader lives on holding the port with no app behind it:
# requests hang, so each check is time-boxed and the log is watched for the failure itself.
backend_startup_failed() {
  if tail -n "+$backend_log_from" "$LOGS/backend.log" | grep -q 'Application startup failed'; then
    echo >&2
    tail -n "+$backend_log_from" "$LOGS/backend.log" | grep -E '\| (WARNING|ERROR) ' | grep -v 'Traceback' | tail -6 >&2
    return 0
  fi
  return 1
}
start backend uv run --directory "$ROOT/backend" uvicorn --factory app.main:serve \
  --host 127.0.0.1 --port "$BACKEND_PORT" --reload --reload-dir "$ROOT/backend/app" \
  --log-config "$ROOT/backend/uvicorn-log.json" \
  --ws-max-size "${UVICORN_WS_MAX_SIZE:-1048576}"
wait_for "The backend" "curl -s -o /dev/null --max-time 2 http://127.0.0.1:$BACKEND_PORT/docs" backend_startup_failed

step "Starting the frontend on port $FRONTEND_PORT"
# Next.js only reads env files from frontend/; hand it the root .env (Clerk's keys) directly.
start frontend bash -c 'set -a; source "$1/.env"; set +a; exec npm --prefix "$1/frontend" run dev -- --port "$2"' \
  _ "$ROOT" "$FRONTEND_PORT"
wait_for "The frontend" "curl -s -o /dev/null --max-time 5 http://localhost:$FRONTEND_PORT"

cat <<SUMMARY

  Frontend     http://localhost:$FRONTEND_PORT
  Backend      http://127.0.0.1:$BACKEND_PORT  (API docs at /docs)
  Recall sees  $PUBLIC_BASE_URL
  Logs         tail -f $LOGS/{backend,frontend,ngrok}.log
               (backend.log rotates at 10 MB; one entry per line, tagged by area)

  Ctrl-C stops everything. The database is your Neon branch; it sleeps by itself after 5 idle minutes.
SUMMARY

# macOS ships bash 3.2, which has no `wait -n`: poll until any of them exits.
while true; do
  for pid in "${PIDS[@]}"; do
    kill -0 "$pid" 2>/dev/null || fail "A process exited; see $LOGS/"
  done
  sleep 2
done
