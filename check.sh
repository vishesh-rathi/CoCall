#!/usr/bin/env bash
# Runs every check the codebase must pass: formatting, lint, types, import contracts and tests, backend then frontend.
# Usage: ./check.sh            everything
#        ./check.sh backend    backend only
#        ./check.sh frontend   frontend only
#        ./check.sh --fast     everything but the test suites
set -euo pipefail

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

step() { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }

if [[ $SCOPE != frontend ]]; then
  cd "$ROOT/backend"
  step "backend: format";  uv run ruff format --check .
  step "backend: lint";    uv run ruff check .
  step "backend: types";   uv run pyright
  step "backend: imports"; uv run lint-imports
  # serve.sh installs no development packages, so the app must import without them.
  step "backend: production install"; uv run --isolated --no-dev python -c "import app.main"
  if ! $FAST; then step "backend: tests"; uv run pytest -q; fi
fi

if [[ $SCOPE != backend ]]; then
  cd "$ROOT/frontend"
  step "frontend: format"; npm run --silent format:check
  step "frontend: lint";   npm run --silent lint
  step "frontend: types";  npm run --silent typecheck
  if ! $FAST; then step "frontend: tests"; npx vitest run; fi
fi

printf '\n\033[1;32mAll checks passed.\033[0m\n'
