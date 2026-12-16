# Post-v9.16.0 Hardening and Documentation Closure (`v9.16.1`)

## Intent

Close all security, isolation, state-integrity, and documentation findings
raised during multi-model post-`v9.16.0` review on `main` across `board`,
cross-runtime `supervision`, the local `127.0.0.1` `dashboard`, and public
user documentation before cutting `v9.16.1`.

## Scope

1. **Board (`shared/board/`):** read-only WAL-safe SQLite opens (`mode=ro` /
   `mode=ro&immutable=1` with `urllib.parse.quote()`), `PRAGMA
   recursive_triggers=ON` append-only trigger enforcement, `.lock` descriptor
   validation via `os.fstat()` before `os.fchmod()`, and global `lift`/`reply`
   with explicit `--project` verification.
2. **Cross-runtime supervision (`shared/supervision/`):**
   - `review.deliver()` observation-task refusal, read-only board `veto` check,
     and generation/target staleness gating (`_fence()` clears pending
     `review_message`).
   - Cron environment propagation (`XDG_STATE_HOME`, `MRCALL_KIT_BOARD_HOME`),
     schema-2 cross-runtime refusal before `dry_run` return, and cron rollback
     that preserves preexisting active bindings/tasks.
   - Atomic target claim replacement (`Ledger.replace_claims`) ordered after all
     SQLite validation and audit writes (`actor`, `update_task`, `task_state`,
     `detach`).
   - Cumulative `retired_spend` preservation when task `target_ids` are
     replaced (without counting post-removal worker spend), pre-observation
     target/binding validation in `create_task` / `update_task_cli`, strict
     current `allowance` freshness checks in `observe_session` and
     `_measurable()`, schema-2 target UUID collision rejection, runtime-scoped
     `store_messages()` keys (`runtime` prefix outside Codex), and strict
     dashboard-channel enforcement (`task_state` rejects CLI `resume` on parked
     or challenging dashboard parks).
3. **Local dashboard (`shared/dashboard/`, `shared/scripts/dashboard.py`):**
   - Symlink install root preservation across `start_daemon`, single-instance
     `fcntl.flock` + `(pid, start_ticks)` stop check, UTF-8 `401` token check,
     standalone stdlib `read_board()`, and per-section degradation across
     `recall`, `board`, and `supervision` in `overview()`.
   - Private Codex `websockets==16.1` venv precedence (`site_packages_dir` +
     stale `websockets` eviction + `ModuleNotFoundError` handling), `--board-home`
     propagation to launched cron environments, pre-probe validation of
     `task.supervisor_id` / `task.target_ids`, non-destructive cron-first launch
     ordering, `retired_spend` support in read-only spend summaries, and full
     DOM rendering of `park.request` (`completed`, `item`, `cites`, `questions`,
     `recommendation`) and `positions` via `textContent`.
4. **Public documentation, landing page, and release notes:** reconcile
   `README.md`, `docs/`, `docs/index.html`, `docs/assets/`, `shared/skills/`,
   and `CHANGELOG.md` so no unshipped capability or mixed-runtime currency/agy
   promise remains on `main`.

## Constraints

- Preserve backward compatibility for active Schema 1 and Schema 2 supervision
  state roots and keep `dashboard` / `board` / `supervision` strictly opt-in.
- Keep all local paths under `~/.config/mrcall-ai-kit/` and
  `~/.local/state/mrcall-ai-kit/` unchanged while public URLs target
  `malemi/pa2s`.
- Complete `doc-check.py`, `doc-critic`, regression/shell/real-user probes, and
  a fresh read-only `gpt-6.3-astra` `xhigh` `APPROVED` review before releasing
  `v9.16.1`.

## Acceptance criteria

- All Layer 1–3 fixes implemented with dedicated regression coverage and passing
  shell + Python test suites (`tests/test_*.sh`, `pytest tests shared/scripts/tests`).
- Isolated real-user verification passes for `PYTHONNOUSERSITE=1` supervision
  venv setup and real dashboard/board/supervision/uninstall flows.
- `python3 shared/scripts/doc-check.py --repo .`, `tests/test_tutorial_covers_features.sh`,
  and independent `doc-critic` pass without `STALE` findings.
- Independent read-only final review on `gpt-6.3-astra` (`xhigh`) returns
  `Verdict: APPROVED` on the commit preceding changelog/baseline release cuts.

## Assumptions

- Preexisting root-only tests in `test_supervision_goal*` skip under non-root
  execution as already documented in `docs/active-context.md`.
