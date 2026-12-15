---
status: completed
---

# Execution Plan — PA²S One-Line `curl | sh` Installer & Showcase Redesign

Brief: [`docs/briefs/2026-12-15-pa2s-curl-installer-and-showcase.md`](../briefs/2026-12-15-pa2s-curl-installer-and-showcase.md)

## M1 — Multi-client `install.sh`, POSIX `get.sh`, and installer verification

- **Dependencies**: Approved brief; existing `install.sh`, `uninstall.sh`, `shared/memory/register.py`, `tests/test_help_is_complete.sh`.
- **Ownership**: Lead edits `install.sh` (extend `--environment` to accept comma-separated `claude,codex,opencode` lists while keeping `both`, `all`, and dormant `memory` intact, and update `--help` text), creates `get.sh` (strict POSIX `sh` bootstrapper with prerequisite checks, client detection, `/dev/tty` prompts when piped interactively, `--clients`/`--features`/`--activate-memory`/`--no-activate-memory`/`--ref`/`--yes`/`--dry-run` flags, `PA2S_SOURCE_DIR`/`PA2S_ARCHIVE_URL`/`PA2S_REPO`/`PA2S_REF` overrides, invoking `install.sh --mode copy --on-exist backup --yes`, keeping hooks dormant under `--yes` alone without `--activate-memory`, passing selected clients explicitly to `recall on` when enabling memory including `codex` and surfacing `/hooks` trust, and printing a non-Git-dependent verification summary via `register.state()`), and adds `tests/test_get_install.sh` (offline via `PA2S_SOURCE_DIR`/`PA2S_ARCHIVE_URL` so `release.sh`'s `tests/test_*.sh` sweep remains network-independent).
- **Verification**:
  - `sh -n get.sh && dash -n get.sh`
  - `bash tests/test_get_install.sh` (piped non-interactive dormant default, explicit `--clients claude,codex --activate-memory --yes`, `--dry-run`, pre-configured home with foreign hook preserved, interactive `/dev/tty` piped pty test, direct `install.sh --environment claude,codex`, and piped `uninstall.sh`)
  - `bash tests/test_memory_install.sh`, `bash tests/test_codex_install.sh`, `bash tests/test_help_is_complete.sh`
  - Fresh reviewer milestone check on M1 before starting M2 or dependent closure.
- **Rollback**: Remove `get.sh` and `tests/test_get_install.sh`; revert `install.sh`.

## M2 — Pop-editorial SVG visuals, `README.md`, `docs/pa2s.md`, and `docs/platforms.md`

- **Dependencies**: M1 complete and reviewed.
- **Ownership**: Lead creates `docs/assets/pa2s-hero.svg` and `docs/assets/pa2s-flow.svg` (pop-editorial palette `#fffdf7`, `#131313`, `#ed3426`, `#153dee`, `#ffe142`), creates `docs/platforms.md` (5 platforms: Claude Code, Codex, OpenCode, Antigravity `agy`, Muse Code `muse`; zero mention of Gemini CLI), rewrites `README.md` (under 400 lines, one-line `curl | sh` front and center, agent-native 60-second walkthrough, visual flow, honest capability bullets preserving parity/sharing/OpenCode-unverified/supervision-experimental boundaries, clean client table linking to `docs/platforms.md`), rewrites `docs/pa2s.md` (6-part story using natural agent commands/prompts, no `python3 ~/.config/mrcall-ai-kit/recall ...` walls), updates `docs/README.md` routing (without duplicating `AGENTS.md` inventory), adds `get.sh` to `AGENTS.md` layout (keeping `AGENTS.md` within `index_max_lines = 200`), and updates `CHANGELOG.md` under `## Unreleased`.
- **Verification**:
  - XML parse validation of `docs/assets/pa2s-hero.svg` and `docs/assets/pa2s-flow.svg`.
  - `python3 shared/scripts/doc-check.py --repo .` clean (no violations, `README.md` under 400 lines, `AGENTS.md` <= 200 lines).
  - Full test suite: all `tests/test_*.sh` and `python3 -m pytest -q tests shared/scripts/tests`.
- **Rollback**: Remove `docs/assets/pa2s-*.svg` and `docs/platforms.md`; restore `README.md`, `docs/pa2s.md`, `docs/README.md`, `AGENTS.md`, and `CHANGELOG.md`.

## M3 — Documentation closure, live public URL verification, and release

- **Dependencies**: M1 and M2 implemented and verified; `doc-end` skill workflow (`Phase 1`–`Phase 5`).
- **Ownership**: Lead reconciles `docs/active-context.md` (keeping this plan `status: active`) and commits the M1/M2 implementation and reconciled docs so `HEAD` holds the reviewed content snapshot. Then lead runs `doc-end` Phase 3–4 without intermediate commits: invokes `doc-critic` (fresh reviewer), invokes separate independent final review (fresh reviewer), runs `doc-check.py --completion check`, immediately runs `doc-check.py --completion finalize` (transitioning this plan `active -> completed` and advancing `doc_baseline_commit` to that reviewed `HEAD`), and commits the metadata-only finalization diff. Next, follows `doc-end` Phase 5 for `v9.15.0`: promotes `## Unreleased` in `CHANGELOG.md` to `## v9.15.0 — 2026-12-15`, commits `CHANGELOG.md`, runs the Phase 5 doc-closure/baseline-finalization update and commit, and pushes `main` to `origin`. After `main` is pushed, executes live public URL verification in a disposable temporary `HOME` (`curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh`, `recall resume` check in a disposable repo, HTTP 200 checks on `pa2s-hero.svg` and `pa2s-flow.svg`, and `curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/uninstall.sh | bash`), then cuts `v9.15.0` via `shared/scripts/release.sh v9.15.0`.
- **Verification**:
  - `doc-critic` clean, separate final review `APPROVED`, `doc-check.py --completion check` & `--completion finalize` pass.
  - Live public `curl | sh` install + `recall resume` handoff recovery in disposable repo + HTTP 200 on SVGs + public `uninstall.sh` cleanup pass.
  - `shared/scripts/release.sh v9.15.0` passes with clean tracked tree and pushed `main`.
- **Rollback**: Revert commits on `main` (or delete tag/release only if not yet published).
