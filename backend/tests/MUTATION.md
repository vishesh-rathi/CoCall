# Mutation testing

Config: `[tool.mutmut]` in `pyproject.toml` (pure modules, Docker-free tests).
Run: `uv run mutmut run` (or a slice, `uv run mutmut run "app.core.figures*"`), then
`uv run mutmut results`; `uv run mutmut show <name>` shows a mutant. `mutants/` is git-ignored.
Keep "no new survivors" in a module you touch. Not yet run over every module in the config.

## Accepted survivors (equivalent or not worth a test)

| mutant | change | why it is accepted |
|---|---|---|
| `app.core.figures.x_canonical__mutmut_22`, `_27` | `lstrip("0")` / `rstrip("0")` → `"XX0XX"` | Strips the set {X, 0}; a number never holds an X. |
| `app.core.rate_limit.xǁRateLimiterǁ__init____mutmut_7`, `_8` | error message text | Copy only; tests match "positive". |
| `app.core.rate_limit.xǁRateLimiterǁ_forget_idle__mutmut_6` | `>` → `>=` | Eviction of a key exactly a window idle; `_recent` drops it anyway, so only memory differs. |
| `app.voice.floor.xǁFloorǁwait_free__mutmut_13` | `left if speaking` → always `min(left, …)` | While anyone speaks the quiet is −inf, so `min` is `left` too. |
| `app.voice.floor.xǁFloorǁwait_free__mutmut_19`, `_20` | gap arithmetic of the timed wait | The wait only re-checks `free()`; a longer or zero timeout changes when it re-checks, not the answer. Catching it would need tight wall-clock bounds. |

Last slice run (Dec 2026): `figures`, `rate_limit`, `floor`: 160 killed, 8 survived (above).
