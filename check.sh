#!/usr/bin/env bash
# Runs every check the codebase must pass: formatting, lint, types, import contracts and tests, backend and frontend.
# The two run at the same time and each runs all its steps, so one run shows everything that is wrong.
# Usage: ./check.sh            everything
#        ./check.sh backend    backend only
#        ./check.sh frontend   frontend only
#        ./check.sh --fast     everything but the test suites
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCOPE=all
FAST=false
for arg in "$@"; do
  case $arg in
    backend | frontend) SCOPE=$arg ;;
    --fast) FAST=true ;;
    *) printf 'Unknown argument: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

FAILED=()

# Runs a named step; its output is shown only if it fails.
step() {
  local name=$1 output
  shift
  if output=$("$@" 2>&1); then
    printf '\033[1;32m ok \033[0m %s\n' "$name"
  else
    printf '\033[1;31mFAIL\033[0m %s\n%s\n' "$name" "$output"
    FAILED+=("$name")
  fi
}

backend_tests() {
  docker info >/dev/null 2>&1 || {
    echo "Docker isn't running: the tests need it for a throwaway Postgres. Start it and run again."
    return 1
  }
  # Each worker has its own Postgres; a file stays on one worker.
  uv run pytest -q -n 3 --dist loadfile
}

check_backend() {
  cd "$ROOT/backend" || return 1
  step "backend: format" uv run ruff format --check .
  step "backend: lint and complexity" uv run ruff check .
  step "backend: types" uv run pyright
  step "backend: import contracts" uv run lint-imports
  # serve.sh installs no development packages, so the app must import without them.
  step "backend: production install" uv run --isolated --no-dev python -c "import app.main"
  $FAST || step "backend: tests" backend_tests
  ((${#FAILED[@]} == 0))
}

check_frontend() {
  cd "$ROOT/frontend" || return 1
  step "frontend: format" npm run --silent format:check
  step "frontend: lint" npm run --silent lint
  step "frontend: types" npm run --silent typecheck
  $FAST || step "frontend: tests" npx vitest run
  ((${#FAILED[@]} == 0))
}

PIDS=()
if [[ $SCOPE != frontend ]]; then check_backend & PIDS+=("$!"); fi
if [[ $SCOPE != backend ]]; then check_frontend & PIDS+=("$!"); fi

result=0
for pid in "${PIDS[@]}"; do wait "$pid" || result=1; done
if ((result)); then
  printf '\n\033[1;31mSome checks failed.\033[0m\n'
else
  printf '\n\033[1;32mAll checks passed.\033[0m\n'
fi
exit "$result"
