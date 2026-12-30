# Retro: CoCall agent environment

Sessions studied (under `~/.claude/projects/-Users-...-CoCall/`): `450d6767` (L4 voice, 19 MB, 12 compactions), `f1949ce1` (L3/L3b verifier + hardening, 22 MB, 14 compactions), `8794dd3e` (L2/L3 + UI, 17 MB), `a59ebbdf` (first code review + mutation run), `7f3dc461` (L1 tickets 02-09), `5d533a54`, `13e472e9`, and the subagent transcripts under each `<id>/subagents/`. Skipped `afa900d5` / `70cd79f8` (this review).

Candidates are ordered by severity. Each has a category, evidence, and the concrete change.

---

## 1. Nothing has been committed since L1, so every check, review, and rollback has no fixed point. Category: AGENTS.md

**Evidence**
- `git log`: the last commit on `mvp-l1` is `9a7523d` from 2026-11-20. All of L2, L3, L3b and L4 is uncommitted: 224 paths in `git status`, with `backend/app/` and migrations 0005–0013 untracked.
- L1 followed a good process: one branch per ticket, merged (`dc00bb0 Merge ticket 07`, ...). After that, subagent prompts said "Do NOT commit" (`450d6767` "Agent Utterances" brief, `8794dd3e` frontend brief), and the user never asked for commits. The harness default ("commit only when asked") therefore froze the tree for two weeks.
- `450d6767` 2026-12-03T10:18: to tell whether a TTS test failure was pre-existing, the agent ran `git stash -q && uv run pytest -q tests; git stash pop`. Because `backend/app/` is untracked, the stash left the tests importing a half-tree, which gave "10 errors during collection" and no baseline. It then fell back to `for i in 1 2 3` re-runs.
- `a59ebbdf`: the reviewer briefs say "the fixed point is the empty tree; most of the code is uncommitted". So the code-review skill reviewed ~29k lines instead of a diff.
- Agents created dangling safety commits by hand: `5b0d01d Snapshot of working tree before code review refactor`, `76b680f Snapshot before review pass`. Both are unreachable and eligible for `git gc`.
- `f1949ce1` Explore brief: "git status shows backend/src/cocall/ largely deleted ... find where backend code lives now". Every session's start-up `gitStatus` still lists 90 `D backend/src/cocall/...` lines and a stray staged `A backend/src/cocall/sarvam/stt.py`.

**Change**
- Add to `CLAUDE.md` (the user's standing permission):
  ```md
  - Commit each ticket on the layer branch once `./check.sh` passes: one commit per ticket, message names the ticket. Subagents commit only on their own worktree branch.
  ```
- One-time cleanup by the user: `git rm --cached backend/src/cocall/sarvam/stt.py && rm -rf backend/src`. Then commit L2–L4 in layer-sized commits so that `git diff`, `git stash` and code-review have a base.

---

## 2. No guardrail: no CI, no git hook, no Claude Code hook. Every check is run by hand. Category: Automated checks

**Evidence**
- The repo has no `.github/`, `.husky/`, `.pre-commit-config.yaml`, `.claude/settings.json` hooks, or non-sample `.git/hooks`. The global `~/.claude/settings.json` has `"hooks": null`.
- The only statement of the checks is `docs/agents/coding-standards.md` § "Checks before a commit". Its trigger never fires because nothing is committed (#1).
- Agents compensated by hand. In `450d6767`: 63 pyright runs (22 with errors), 62 ruff runs (18 with errors), 130 pytest runs. `f1949ce1` was similar (63 / 22, 70 / 11, 100).
- A miss reached the user in `7f3dc461`: "There are import errors in the code, and I want type errors to be handled using Pyright" (11× `reportMissingImports`).
- The tree is green right now (`ruff format --check`, `ruff check`, `pyright`: 0 errors; pyright takes 12 s). A hook is cheap to run and would keep it green.

**Change**
- `check.sh` at the repo root, as the single source of truth:
  ```bash
  #!/usr/bin/env bash
  # ./check.sh        lint + types + tests (backend and frontend)
  # ./check.sh --fast lint + types only (~20 s), used by the Claude Code Stop hook
  set -euo pipefail
  ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  cd "$ROOT/backend"
  uv run ruff format --check . && uv run ruff check . && uv run lint-imports && uv run pyright
  cd "$ROOT/frontend"
  npm run -s lint && npm run -s typecheck && npm run -s format:check
  [[ "${1:-}" == "--fast" ]] && exit 0
  cd "$ROOT/backend" && uv run pytest -q
  cd "$ROOT/frontend" && npm test --silent
  ```
- `.claude/settings.json`. This works even with no commits. Exit 2 blocks the stop and feeds stderr back to the agent. `stop_hook_active` prevents a loop.
  ```json
  {
    "hooks": {
      "Stop": [{ "hooks": [{ "type": "command",
        "command": "jq -e '.stop_hook_active' >/dev/null && exit 0; \"$CLAUDE_PROJECT_DIR\"/check.sh --fast >&2 || exit 2" }] }]
    }
  }
  ```
- `.pre-commit-config.yaml` for commits (#1):
  ```yaml
  repos:
    - repo: local
      hooks:
        - id: check
          name: ./check.sh
          entry: ./check.sh
          language: system
          pass_filenames: false
  ```
- Replace the whole "Checks before a commit" section in `coding-standards.md` with: `Done means ./check.sh passes.` Add the same line to `CLAUDE.md`.

---

## 3. Two docs contradict each other on configuration, and the code followed the looser one. Category: Coding standards

**Evidence**
- `docs/agents/coding-standards.md` (Code): "Configuration ... stays a small fixed set. A new setting must be something an operator really varies per deployment; anything else is a named constant."
- `docs/agents/architecture.md:156`: "Tuning (speech detection, Sarvam pacing ..., upload caps) is settings too ... so nothing is retuned by editing code", followed by the nine `*Limits`/`*Timing` dataclasses with `from_settings`.
- Result: `core/config.py` has about 100 fields, `.env.example` has 102 variable lines (14.6 KB, including the 222-voice Bulbul catalogue), and `main.py` has 23 `from_settings` calls.
- Origin is `f1949ce1` 2026-12-02T09:59. The user said "I don't want constants and thresholds to be flooded all around the codebase ... use environment variables", and the hardening pass turned every constant into a setting. At 10:36 the user asked: "all these constants and thresholds which are dumped into the .env.example ... I don't need to tune them as of now, right?"

**Change**
- Delete `architecture.md:156`, keeping only its last sentence (cross-field rules checked at startup). The standard stays as the single source of truth.
- Add a reviewer rule under a new `## Review` heading in `coding-standards.md`: "Every new `Settings` field names, in its docstring, the operator who varies it per deployment; a tuning value without one is a module constant."
- Mechanical backstop in `tests/core/test_config.py`: `assert len(Settings.model_fields) <= 30`. Pick the cap after the cull; it makes growth a visible diff.
- Move the voice catalogue out of `.env.example` and keep a link to Sarvam's speaker page.

---

## 4. `architecture.md` is a 44 KB narrative and changelog, not a map. Category: Navigation

**Evidence**
- 186 lines but 44,240 bytes. 14 lines are over 800 characters: line 144 is 3,426 characters, and lines 137 and 140 are about 2,450.
- §"Runtime flow (L1)" and §"(L2 and L3)" (lines 123–151) retell each ticket ("**Wake Phrase** (ticket 33)", "**Interruptions** (ticket 35)", "**Mute** (ticket 36)") down to env-var names, and they restate code.
- Read cost: read whole in 23 of 62 subagent transcripts, and 1–3 times per main session (cat + Read at the start of `450d6767`).
- Write cost: it is edited after every ticket. `450d6767` patched it 14 times through `python3 ... rep(old, new)` scripts, `f1949ce1` 5 times. This is sediment: adding feels safe, so nothing is removed.
- The dependency rules (lines 93–121) are prose an agent has to parse. They currently hold, which I verified by import grep: `meetings` → accounts, bridge, core, transcript; `voice` → bridge, core, speech, transcript; `openai` only in `llm/openrouter.py`; `boto3` only in `aws/`. Because they hold, they can become a check.

**Change**
- Keep the tree (lines 5–91) and a ≤30-line "Dependency direction" list. Replace "Runtime flow", "Configuration and validation", "Logging" and "Guardrails" with one pointer line each to the ADR or module docstring that owns them (ADR 0015 for voice, ADR 0016 for guardrails, `core/logs.py` docstring). Target: ≤150 lines, ≤12 KB, no line over 200 characters.
- Turn the dependency prose into `import-linter` (add `import-linter` to the dev group; `lint-imports` is already in `check.sh`) in `backend/pyproject.toml`:
  ```toml
  [tool.importlinter]
  root_package = "app"
  include_external_packages = true

  [[tool.importlinter.contracts]]
  name = "Domain modules reach vendors only through their adapter's protocol"
  type = "forbidden"
  source_modules = ["app.meetings", "app.transcript", "app.answers", "app.invocations",
                    "app.verifier", "app.materials", "app.voice", "app.export"]
  forbidden_modules = ["app.recall", "app.sarvam", "app.aws", "app.tinyfish", "app.clerk"]

  [[tool.importlinter.contracts]]
  name = "One owner per vendor SDK"
  type = "forbidden"
  source_modules = ["app.meetings", "app.transcript", "app.speech", "app.answers", "app.invocations",
                    "app.verifier", "app.materials", "app.voice", "app.export", "app.ingest", "app.api"]
  forbidden_modules = ["openai", "boto3", "websockets"]

  [[tool.importlinter.contracts]]
  name = "core is a leaf; nothing imports main"
  type = "forbidden"
  source_modules = ["app.core"]
  forbidden_modules = ["app.meetings", "app.transcript", "app.speech", "app.answers", "app.voice",
                       "app.verifier", "app.materials", "app.ingest", "app.api", "app.main"]
  ```
  `tests/api/test_access.py` already walks routes for `VisibleMeeting`. That is the same pattern: prose rule → test.

---

## 5. Mechanical coding-standard violations reach review, and the reviewer spends its budget on them. Category: Coding standards → Automated checks

**Evidence** (`a59ebbdf`, Standards reviewer hand-back, sections 1–2)
- Logger named `logger` in 5 files, where the rule is `log`.
- A React hook in `lib/stored.ts`, where the rule is hooks in `hooks/`.
- Dead exports: `getMe`, `UserSchema`, `formatRelative`, 5 exported-but-local constants, `__all__` entries with no outside user, `Services.answers` never read.
- About 40 lines of unused CSS keyframes and unused props `action`, `actions`, `className`, `now`.
- Each of these is a fixed pattern. They were fixed once, but nothing stops a recurrence.

**Change**
- Ruff (`backend/pyproject.toml`):
  ```toml
  [tool.ruff.lint]
  select = ["E", "F", "W", "I", "B", "UP", "SIM", "RUF", "ASYNC", "TID", "ERA", "ARG", "PT"]
  [tool.ruff.lint.flake8-tidy-imports]
  ban-relative-imports = "all"
  [tool.ruff.lint.flake8-tidy-imports.banned-api]
  "os.environ".msg = "Read configuration through app.core.config.Settings"
  "os.getenv".msg = "Read configuration through app.core.config.Settings"
  [tool.ruff.lint.per-file-ignores]
  "app/core/config.py" = ["TID251"]
  "tests/**" = ["ARG"]
  ```
  Today this adds 1 `ERA001` (`voice/interruptions.py:49`), 2 `ARG001` in `app` (`export/document.py:97`, `voice/wake.py:59`) and a few `PT`.
- Logger name: add a line to `check.sh`: `! grep -rn '^logger = logging.getLogger' backend/app || exit 1`.
- Frontend `eslint.config.mjs`. `lib/clerk-appearance.ts` uses a type-only import, which `allowTypeImports` permits.
  ```js
  { files: ["lib/**"], rules: { "@typescript-eslint/no-restricted-imports": ["error",
      { paths: [{ name: "react", allowTypeImports: true, message: "React code goes in hooks/ or components/" }] }] } },
  ```
- Dead code: add `knip` to the frontend (`"knip": "knip"`, run in `check.sh`), and add `vulture app --min-confidence 80` with a whitelist file for FastAPI route functions.
- Then delete from `coding-standards.md` the sentences the tools now enforce (relative imports, `os.environ`, logger name, hooks location). The doc keeps only judgement calls.

---

## 6. The user's anti-over-engineering prompts are no-ops; the reviewer needs named smells, and review must run per ticket. Category: Coding standards / No-ops

**Evidence**
- The same exhortation was typed in four sessions: `7f3dc461` ("strategic programmer ... not slop"), `f1949ce1` 11:34 ("if two lines are needed ... no need to put 50 lines"), `a59ebbdf`, and this review. The code still accumulated what `a59ebbdf`'s reviewer listed:
  - single-implementation Protocols (`KeytermPicker`, `MaterialSource` declared twice)
  - one-method model wrappers (`ClaimSpotter`, `VerdictJudge`)
  - `CheckedInBackground` duplicated as `InBackground`
  - varargs always called with one argument
  - nullable "legacy" columns for migration 0009 that was never deployed
  - a 3-part `PASSWORD_RULES` array for one length rule
  - an estimated 250–300 removable lines after two layers
- `coding-standards.md` has only "No speculative generality", which is too weak a word to change the default.
- Review ran once per two layers (`a59ebbdf`, 2026-11-25) and then not again until now. Over-built code had already been built upon by then.

**Change**
- Add under `## Review` in `coding-standards.md` (reviewer-facing, judgement calls):
  ```md
  - **YAGNI smells**: a Protocol with one implementation and no test fake; a class or wrapper around one call; a parameter only a test sets; backward compatibility for data never deployed (no migration on Neon `production`); a setting no operator varies (see Code). Each is deleted, not justified.
  - **Defensive code**: `except Exception` only at a task-group or request boundary, with `log.exception`; elsewhere catch the specific error or let it raise.
  ```
- Process (CLAUDE.md, one line, alongside #1): `After each ticket: /code-review against the previous ticket's commit.`

---

## 7. Tests can reach real vendors, and flaky-test hunts have no tool. Category: Automated checks

**Evidence**
- `f1949ce1` 2026-12-01T11:59: a default (non-`live`) pytest run logged `RecallApiError: Recall API returned 401 ... Invalid API token ... another Recall region` from `app.invocations.chat`. A test hit `ap-northeast-1.recall.ai` over the network. `tests/conftest.py:20` already blocks `.env`, but nothing blocks sockets.
- Flake hunts: `450d6767` 13:04 (`test_a_stream_sarvam_closed_while_idle_is_replaced`, `for i in 1 2 3 4 5`), 08:11 (`for i in 1 2 3; do uv run pytest -q -p no:randomly` → 120 s timeout → backgrounded), 10:16–10:18 (`test_switching_language_opens_streams_in_the_new_voice`, then the failed `git stash`). `f1949ce1` 13:44 (`test_the_verifier_hears_once_that_a_call_ended`, 5 re-runs, then rewritten off an `anyio.sleep` poll after `ASYNC110`).

**Change**
- Add `pytest-socket` and set `addopts = "-m 'not live' --disable-socket --allow-unix-socket --allow-hosts=127.0.0.1,localhost,::1"`. testcontainers uses the Docker unix socket and a localhost port. In `conftest.py`, give `live` tests `pytest.mark.enable_socket` through `pytest_collection_modifyitems`.
- Add `pytest-repeat` to the dev group and one line under Tests in `coding-standards.md`: "Suspected flake: `uv run pytest <id> --count 20 -x`. Wait on events, not sleeps (`ASYNC110` already flags the loop form)."

---

## 8. Frontend formatting is unconfigured, so agents guess. Category: Automated checks

**Evidence**
- No Prettier dependency or config in `frontend/`. `8794dd3e` ran `ls -a | grep -i prettier; grep -n prettier package.json` and found nothing.
- It then ran `npx prettier --print-width 100 --write ...` with a guessed width, 21 times in that session, 15 in `450d6767` and 11 in `f1949ce1`. Each run downloads ad-hoc Prettier through npx, and no check enforces the output.

**Change**
- `npm i -D prettier eslint-config-prettier`.
- `frontend/.prettierrc.json`: `{ "printWidth": 100 }`. `.prettierignore`: `components/ui/`, `reports/`, `.stryker-tmp/`.
- Scripts: `"format": "prettier --write ."` and `"format:check": "prettier --check ."` (already in `check.sh`).
- Append `prettier` to the `eslint.config.mjs` extends list.

---

## 9. Mutation testing is configured but not wired, and its scope stopped at L2. Category: Automated checks

**Evidence**
- `[tool.mutmut]` in `backend/pyproject.toml` and `frontend/stryker.config.json` + `test:mutation` exist. Neither is mentioned in `CLAUDE.md`, `coding-standards.md` or any ticket.
- The only runs were in `a59ebbdf` on 2026-11-25: 305 mutants, 54 with no tests, 28 survived. `backend/mutants/` and `frontend/reports/mutation/` are left from that day.
- `backend/mutants/` is a stale full copy of `app/` and `tests/`. It is gitignored, so `rg` skips it, but `grep -r` from `backend/` returns duplicate hits (seen in `a59ebbdf`).
- `only_mutate` omits every pure module added since: `voice/interruptions.py` (293 lines, no I/O imports), `voice/wake.py`, `voice/speakable.py`, `answers/guardrails.py`, `llm/guardrails.py`, `transcript/romanised.py`, `verifier/evidence.py`. The user asked for "proper mutation testing" in this review.

**Change**
- Add those modules to `only_mutate`, and their tests (`tests/voice/test_interruptions.py`, `test_wake.py`, `test_speakable.py`, `tests/answers/test_guardrails.py`, `tests/llm/test_guardrails.py`, `tests/transcript/test_romanised.py`) to `tests_dir`.
- Add `./check.sh --mutation`: `cd backend && uv run mutmut run && uv run mutmut results; rm -rf mutants`, then `cd frontend && npm run test:mutation`.
- Make it a layer-acceptance step: in each layer's acceptance ticket (10, 16, 19, 30, 37 pattern), add "no surviving mutants in this layer's pure modules, or each one listed with a reason."

---

## 10. Agents rebuild the same DB and vendor probes from scratch. Category: Information access / Tool economy

**Evidence**
- `450d6767` (10:34 and about five more times): `cd .. && set -a && source .env && set +a && cd backend && uv run python - <<'EOF' ... asyncpg.connect(os.environ["DATABASE_URL"].replace("postgresql+asyncpg","postgresql"))`, rewritten each time.
- `f1949ce1` 13:50–13:51: wrote `/tmp/verdicts.py`, `/tmp/gate.py` and `/tmp/judge.py` to query rows and replay the gate and judge on real data, then deleted them.
- `f1949ce1` 13:37: built `/tmp/sarvamprobe/probe.py` to replay audio against Sarvam. That probe found the real bug (Sarvam splits Utterances past ~18 s), so it is worth keeping.

**Change**
- `backend/scripts/sql.py` (read-only; Settings already reads `.env`):
  ```python
  """Read-only query against DATABASE_URL: uv run python -m scripts.sql "select ..." """
  import asyncio, sys
  from sqlalchemy import text
  from app.core.config import get_settings
  from app.core.db import create_engine

  async def main(query: str) -> None:
      engine = create_engine(get_settings().database_url)
      async with engine.connect() as conn:
          await conn.execute(text("SET TRANSACTION READ ONLY"))
          for row in await conn.execute(text(query)):
              print(*row, sep=" | ")
      await engine.dispose()

  asyncio.run(main(sys.argv[1]))
  ```
- Keep `scripts/sarvam_probe.py` (from the `/tmp/sarvamprobe` one) next to it.
- Add one `CLAUDE.md` pointer: `- Debugging a live call: logs/backend.log, then backend/scripts/ (sql.py read-only DB, sarvam_probe.py).`

---

## 11. Sessions span whole layers: 242 tool calls in one turn, 12–14 compactions. Category: Tool economy

**Evidence**
- `450d6767`: one turn ("Complete all other tickets ... start from ticket 35", resumed after "Your response above was cut off mid-stream") ran 242 tool calls. The session compacted 12 times. `f1949ce1` compacted 14 times, with turns of 106, 128 and 129 tool calls.
- The "cut off mid-stream" resume prompt appears 4 times across these sessions. After each compaction, the start-up reads (spec, GLOSSARY, 44 KB architecture, standards) are paid again.

**Change**
- One session (or one `implement` subagent in a worktree) per ticket, with a commit at the end (#1).
- Trimming `architecture.md` (#4) cuts the per-start cost by about 30 KB.

---

## 12. Edits made with unasserted `str.replace` scripts fail silently. Category: Tool economy

**Evidence**
- `450d6767`: 176 python/sed edits against 32 Edit/Write calls. `f1949ce1`: 155 against 85.
- Of the python `.replace()` edit scripts, about a third have no `assert old in s`/`count == 1` (450d6767: 125 scripts, 90 asserted; f1949ce1: 112, 58 asserted).
- `f1949ce1`: "The header edit didn't apply, so the table has one column too few in its header."
- The harness warned "This command modified N files you've previously read" 50 times in `450d6767` and 54 in `f1949ce1`.

**Change**
- In user-global `~/.claude/CLAUDE.md`: `Code edits go through Edit; a scripted multi-file replace asserts s.count(old) == 1 before writing.`

---

## 13. Steering files carry template sediment, and the frontend's agent file is never loaded. Category: No-ops / AGENTS.md

**Evidence**
- `CLAUDE.md` § "Triage labels" lists the five default labels, and `docs/agents/triage-labels.md` maps each one to itself. It still ends with the template's "Edit the 'Label in our tracker' column to match...".
- `docs/agents/domain.md` spends half its length on the multi-context layout and on "if these files don't exist, proceed silently", while this repo is single-context and the files exist.
- `frontend/AGENTS.md` (Next.js 16's "read `node_modules/next/dist/docs/`" rule) is not a file Claude Code loads. The docs were opened only 13 times across all transcripts.
- `.scratch/mvp/spec.md` (12 KB) is pointed to as "Current spec and tickets", but tickets 11–37 are untracked. Ticket 11 was built but left `ready-for-human`, which the `a59ebbdf` spec review flagged.

**Change**
- `CLAUDE.md`:
  - Replace the triage section with one line: `Triage labels: docs/agents/triage-labels.md.`
  - Add `Done means ./check.sh passes.` (#2), the commit line (#1) and the debugging pointer (#10).
- `triage-labels.md`: delete the last line.
- `domain.md`: delete the multi-context block and the "proceed silently" paragraph.
- Create `frontend/CLAUDE.md` containing only `@AGENTS.md`, so the Next.js rule loads when work enters `frontend/`.

---

## 14. Flat `frontend/components/` (43 files). Category: Navigation

**Evidence**
- `ls frontend/components`: 41 `.tsx` files plus `auth/` and `ui/` at one level. The user raised this in the current session's brief.
- `architecture.md:86` describes it only as "Screens and their parts".

**Change**
- Group by screen: `components/{meeting,ask,materials,corrections,voice,meetings-list,layout}/`, keeping `auth/` and `ui/`. Each component's test moves with it.
- Update the one tree line in `architecture.md`. A tree entry per folder is enough navigation, and no prose is needed.
