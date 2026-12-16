---
status: completed
---
# Post-v9.16.0 Hardening and Documentation Closure (`v9.16.1`)

Brief: [2026-12-16-v9161-hardening-and-docs.md](../briefs/2026-12-16-v9161-hardening-and-docs.md)

## Goal and delivery contract

Resolve every blocking finding raised during the multi-model post-`v9.16.0`
reviews and `gpt-6.3-astra` (`xhigh`) `REVISE` verdict, reconcile public docs,
landing site, and SVGs with `main` code reality, verify end-to-end, obtain a
fresh `gpt-6.3-astra` `APPROVED` verdict, and cut `v9.16.1` via
`shared/scripts/release.sh v9.16.1`.

Note: Because remediation lands as hotfix `v9.16.1` directly on top of
`v9.16.0` (`main` commits `33b9c9d..e81675d` plus remediation commits), the
ordered milestones below record the paired brief/plan trace, intermediate
reviews, and final release gates for the integrated `v9.16.0..v9.16.1` delta.

## Milestones

1. **M1 — Initial Layer 1–3 hardening & doc reconciliation (`f55f25f`)**
   - Hardened `shared/board/` (`mode=ro`/`immutable=1`, `urllib.parse.quote`,
     `recursive_triggers=ON`, `.lock` `fstat`, global `lift`/`reply`),
     `shared/supervision/` (`review.deliver()` veto/observation check, cron env
     propagation, atomic `replace_claims`, cross-runtime `refresh` keys,
     dashboard channel reply rules), and `shared/dashboard/` (private venv
     support, isolated preview, `launch_supervision` validation, `flock` /
     race-safe `stop_dashboard`, `401` UTF-8 token check).
   - Ran 21 `tests/test_*.sh`, isolated `PYTHONNOUSERSITE=1` venv probe,
     isolated real-user E2E dashboard/board/supervision trial, 500 affected
     pytest tests (28 root-only skipped), `doc-check.py`, and two `doc-critic`
     passes (`APPROVED` on the 6 doc fixes prior to `e81675d`).
   - Fresh `gpt-6.3-astra` (`xhigh`) final review on `v9.16.0..e81675d` returned
     **REVISE** with 12 concrete blocking findings plus the missing `v9.16.1`
     work trace.

2. **M2 — Remediation of all 12 `gpt-6.3-astra` findings (current)**
   - **Finding 1 (cron rollback):** `cron.activate()` preserves preexisting
     active bindings on cron failure; `launch_supervision()` activates cron
     before creating the dashboard mandate/task so failed cron launches neither
     pause existing tasks nor orphan the new task ID.
   - **Finding 2 (atomic claim updates):** `create_task()`, `update_task()`,
     `task_state()`, and `detach()` validate `actor` up front and execute
     `_claim()` / `_release()` only after SQLite mutations, triggers, and
     audit rows succeed.
   - **Finding 3 (cumulative worker-replacement spend):** `update_task()`
     retires removed targets' deltas into `retired_spend` / `retired_by_session` /
     `retired_unknown` and clears their baselines; both `Store.spend()` and
     `dashboard/data.py:_ro_task_spend()` accumulate retired + active spend.
   - **Finding 4 (stale/removed-target review delivery):** `_fence()` clears
     `review_message`, `review.py` stamps `generation` onto queued
     `review_message` state, and `deliver()` refuses delivery if `target` was
     removed or `generation` drifted.
   - **Finding 5 (dashboard channel CLI boundary):** `task_state(..., action='resume')`
     refuses resuming parked or challenging dashboard-channel tasks via CLI.
   - **Finding 6 (schema-2 target collision & runtime message keys):**
     `Store.bind()` checks existing binding `target_ids` in schema < 3;
     `observe.store_messages()` scopes non-Codex `messages.id` and `ref` by
     runtime so colliding UUID + message ID across Claude and Codex persist
     without overwriting.
   - **Finding 7 (validate before observe):** `cli.create_task()` and
     `cli.update_task_cli()` validate targets/binding/revision/changes before
     calling `observe.baseline()`; `dashboard/data.py` validates
     `task.supervisor_id` and `task.target_ids` before transport probes or
     staging.
   - **Finding 8 (stale allowance freshness):** `observe_session()` clears stale
     `allowance` when `allowance` is missing or flagged `unknown`; `_measurable()`
     refuses `stale_since` or `'allowance' in unknown`.
   - **Finding 9 (`--board-home` cron propagation):** `server.py` passes
     `self.state.board_home` into `launch_supervision(..., board_home=...)`,
     exporting `MRCALL_KIT_BOARD_HOME` to `Cron`.
   - **Finding 10 (private venv `websockets` precedence):** `launch_supervision()`
     prepends `site_packages_dir` to `sys.path[0]`, evicts non-venv
     `websockets*` modules from `sys.modules`, and catches `ModuleNotFoundError`
     in `importlib.util.find_spec()`.
   - **Finding 11 (overview per-section degradation & UI fields):** `overview()`
     catches errors independently across `recall`, `board`, and `supervision`;
     `ui.py` renders `section.error`, `park.request.item`, and
     `park.request.cites` safely via `textContent`.
   - **Finding 12 (public promises & SVGs):** `README.md`, `docs/index.html`,
     `docs/assets/pa2s-flow.svg`, `docs/assets/pa2s-hero.svg`, and
     `docs/assets/pa2s-pillars.svg` aligned with token-only mixed-runtime
     limits and current `main` client continuity (`Claude Code`, `Codex`,
     `OpenCode`, with zero unshipped branch claims on `agy`).

## Verification & closure evidence

- Primary hardened suites (`tests/test_board_core.py`,
  `tests/test_supervision_cross_runtime.py`, `tests/test_dashboard_server.py`,
  `tests/test_board_dashboard_install.py`): `27 passed in 73.80s` (including
  `test_v9161_review_remediation_invariants`,
  `test_v9161_review_remediation_dashboard` with HTTP `/api/overview`
  per-section degradation and `node` execution of `ui.APP_JS`).
- Core & Claude supervision suites (`tests/test_supervision_clock.py`,
  `tests/test_supervision_review.py`, `tests/test_supervision_closing.py`,
  `tests/test_supervision_contract.py`, `tests/test_supervision_transport.py`,
  `tests/test_supervision_claude_cli.py`,
  `tests/test_supervision_claude_transport.py`): `120 passed in 392.37s`.
- Shell suites & site/docs gates: all 21 `tests/test_*.sh` passed on M1;
  `tests/test_tutorial_covers_features.sh` and `tests/test_get_install.sh`
  passed after M2 docs updates; `docs/assets/*.svg` XML parse + `node --check`
  on `docs/index.html` script passed; `python3 shared/scripts/doc-check.py
  --repo .` reports `MECHANICAL GATE CLEAN`; `docs/active-context.md` shape
  check PASS.
- Real-user isolated checks: `PYTHONNOUSERSITE=1` supervision venv
  `runtime.py setup` (`python_interpreter()`, `site_packages_dir()`) +
  `python3 -I` Codex preview venv import check passed; isolated XDG
  install/board/dashboard/uninstall E2E trial (`E2E_REAL_USER_TRIAL: PASS`).
- Follow-up `doc-critic` and fresh `gpt-6.3-astra` (`xhigh`) final review
  gating `v9.16.1` release.

## Work-trace decision

Keep this `2026-12-16-v9161-hardening-and-docs` brief + plan pair in Git as
the completed v9.16.1 hotfix trace linked from `docs/active-context.md`.
