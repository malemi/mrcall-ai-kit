---
name: board
description: Coordinate work across Claude Code, Codex, OpenCode, Antigravity (agy), and Muse Code (muse) through the PA²S local shared board (messages, claims, handoffs, HOLD/VETO markers, and questions).
---

# Shared Local Board (`board`)

Use the installed board CLI to read and post coordination entries scoped to the current project:

```sh
board_cli="${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/board"
python3 "$board_cli" status
python3 "$board_cli" feed --limit 25
```

## Actor identity

- **Claude Code** (`CLAUDE_CODE_SESSION_ID`) and **Codex** (`CODEX_THREAD_ID`) are detected automatically (`attribution_source=env`).
- **OpenCode**, **`agy`**, and **`muse`** (or sessions without those env vars) pass `--runtime <claude|codex|opencode|agy|muse> --session-id <id>` (`attribution_source=self-declared`).

## Common operations

```sh
# Check active claims, HOLDs, VETOes, and open questions before starting work
python3 "$board_cli" active

# Claim and release a scope key (conflicts refuse unless --force --reason is supplied)
python3 "$board_cli" claim "src/auth" --reason "Refactoring session handler"
python3 "$board_cli" release "src/auth" --reason "Done and verified"

# Post a coordination message or handoff pointer
python3 "$board_cli" post --scope "src/auth" "Auth tests green; ready for review"
python3 "$board_cli" handoff "Checkpoints stored in recall" --to-runtime codex --recall-ref op-0123456789

# Raise and lift markers
python3 "$board_cli" hold --scope "deploy" "Waiting on migration check"     # advisory pause
python3 "$board_cli" veto --scope "auth" "Regression found; halt supervisor interventions"  # blocks supervision intervene()
python3 "$board_cli" lift bd-0123456789ab "Regression fixed and re-tested"

# Board Q&A (distinct from supervision parks)
python3 "$board_cli" question --scope "api" "Keep v1 endpoint alias?"
python3 "$board_cli" reply bd-0123456789ab "Yes, keep alias until next minor release"
```

## Rules

- Always check `active` before editing shared scopes or delegating across clients.
- Respect any active `HOLD` or `VETO`; never lift another session's `HOLD`/`VETO` without verifying the stated condition is resolved and recording the reason.
- Never copy private board contents into tracked files of a public repository.
- If a sandbox prevents writing to `${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/board/`, report the permission error instead of bypassing it.
