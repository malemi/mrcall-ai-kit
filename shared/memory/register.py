"""Register the mrcall-ai-kit memory feature (`recall on` / `recall off`).

Owned by the packaging stream of milestone M2
(docs/execution-plans/2026-12-06-session-recall.md). This module is the one
place that edits a client's own configuration for the memory feature: Claude
Code's `settings.json`, Codex's `hooks.json`, and the OpenCode plugin
directory. It never writes Codex's trust store (`~/.codex/config.toml`) and
never changes a client setting the kit did not itself register; a foreign
hook or plugin in the same event/group is left untouched.

`main(argv)` implements `recall on [CLIENT...]` and `recall off [CLIENT...]`;
`state()` reports, per client, what is registered and what the operator still
has to do, for `recall status` to print. Both are called by the `recall`
entry point (`shared/scripts/session_recall.py`); this module is also
directly runnable for development and testing: `python3 register.py on
claude`.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path
import shutil
import tempfile


CLIENTS = ("claude", "codex", "opencode")
# Activated only when named. The kit's Codex hooks have not been observed in a native
# session since their command was last corrected (docs/memory.md, "Measured support"),
# so a bare `recall on` leaves them out and says so.
NAMED_ONLY = ("codex",)
# Per section 5a of the M2 design contract: Claude Code also gets StopFailure
# and PreCompact; Codex needs neither (no comparable after-compaction need and
# no failed-turn event observed in the probes).
# M3 adds PostToolUse to Claude only: the one client whose `additionalContext` output this
# milestone confirmed (docs/memory.md, "Inside a turn"), for the checkpoint request mid-turn
# where the Stop boundary alone would wait too long. Milestone review of M3, finding B5: this
# stays registered by default because its own per-call cost was cut to about 7ms when nothing is
# due (`importer.peek_live_occupancy`, never the full `import_session`); the mid-turn REQUEST
# itself is a separate, opt-in switch (`checkpoint.CLAUDE_POSTTOOLUSE_OPT_IN_ENV`, off by
# default) after two real trials found the real API refusing the turn outright when it fired.
# Codex is not given this event at all: its own PostToolUse output field for a mid-turn addition
# is not yet observed native, so registering it would only cost a hook call per tool use for no
# effect; its checkpoint request still reaches it at the Stop boundary, already registered below.
CLAUDE_EVENTS = ("Stop", "StopFailure", "SessionEnd", "SessionStart", "PreCompact", "PostToolUse")
CODEX_EVENTS = ("Stop", "SessionEnd", "SessionStart")


def home() -> Path:
    return Path(os.environ.get("HOME", str(Path.home()))).expanduser()


def kit_dir() -> Path:
    return Path(os.environ.get("MRCALL_KIT_HOME", str(home() / ".config" / "mrcall-ai-kit")))


def recall_entry() -> Path:
    return kit_dir() / "recall"


def codex_home() -> Path:
    # Same resolution as shared/memory/paths.py's codex_home(): the real Codex client reads
    # CODEX_HOME when set, $HOME/.codex otherwise. register.py duplicates the one-line lookup
    # rather than importing paths (its own home()/kit_dir() already duplicate paths.py's
    # equivalents) because its docstring promises it also runs standalone, outside the package
    # a relative import would need (`python3 register.py on claude`).
    return Path(os.environ.get("CODEX_HOME", str(home() / ".codex")))


def opencode_adapter() -> Path:
    # Kept outside kit_dir()/"memory": that whole directory is one installed
    # copy (or symlink) of the shared/memory/ Python package, and a second
    # install entry nested inside it would write through a symlinked
    # directory into the checkout itself.
    return kit_dir() / "memory-opencode" / "memory.ts"


def flag_path() -> Path:
    return kit_dir() / "memory.on"


def events(runtime: str) -> tuple[str, ...]:
    if runtime == "claude":
        return CLAUDE_EVENTS
    if runtime == "codex":
        return CODEX_EVENTS
    raise ValueError(runtime)


def command(event: str, runtime: str) -> str:
    return f'python3 "{recall_entry()}" hook {event} --client {runtime}'


def settings_path(runtime: str) -> Path:
    if runtime == "claude":
        return home() / ".claude" / "settings.json"
    if runtime == "codex":
        return codex_home() / "hooks.json"
    raise ValueError(runtime)


# Claude Code's documented default when its own `cleanupPeriodDays` setting is unset (design
# contract/docs/memory.md, "deleted after 30 days by default").
CLAUDE_DEFAULT_CLEANUP_DAYS = 30


def retention(runtime: str) -> dict[str, object]:
    """This client's own retention of session files, read from its settings and never changed
    (task B6: a plan deliverable `recall status` must report -- "each client's own retention of
    session files"). Claude Code is the only one of the three with a real setting to read
    (`cleanupPeriodDays` in `settings.json`); Codex only ever compresses an old rollout, and
    OpenCode has no deletion observed at all, so both simply report that nothing is deleted."""
    if runtime != "claude":
        return {"deletes_sessions": False}
    days, used_default = CLAUDE_DEFAULT_CLEANUP_DAYS, True
    try:
        value = read_json(settings_path("claude")).get("cleanupPeriodDays")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            days, used_default = value, False
    except (OSError, ValueError):
        pass
    return {"deletes_sessions": True, "cleanup_period_days": days, "default": used_default}


def hook_for(event: str, runtime: str) -> dict[str, object]:
    hook: dict[str, object] = {"type": "command", "command": command(event, runtime)}
    # Claude Code gives a SessionEnd hook about 1.4s (probe,
    # memory-probes-20261207/claude/NOTES.txt); Codex caps SessionEnd at 3s
    # regardless of what is asked (probe, .../codex/FINDINGS.txt Q2 EXTRA SRC).
    # Both leave headroom for the hook's own one-second import budget.
    if event == "SessionEnd":
        hook["timeout"] = 1
    return hook


def is_owned_command(value: object) -> bool:
    return isinstance(value, str) and value.startswith(f'python3 "{recall_entry()}" hook ')


def is_owned_group(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    hooks = value.get("hooks")
    if not isinstance(hooks, list):
        return False
    return any(isinstance(item, dict) and is_owned_command(item.get("command")) for item in hooks)


def read_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"{path} must contain a JSON object")
    return value


def atomic_json(path: Path, value: dict[str, object], dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".memory.bak"))
    fd, raw = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp = Path(raw)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def registered_events(runtime: str) -> set[str]:
    value = read_json(settings_path(runtime))
    hooks = value.get("hooks", {})
    if not isinstance(hooks, dict):
        return set()
    found = set()
    for event in events(runtime):
        groups = hooks.get(event)
        if isinstance(groups, list) and any(is_owned_group(group) for group in groups):
            found.add(event)
    return found


def json_enabled(runtime: str) -> bool:
    expected = set(events(runtime))
    return bool(expected) and registered_events(runtime) == expected


def mutate_json(runtime: str, enable: bool, dry_run: bool) -> bool:
    path = settings_path(runtime)
    value = read_json(path)
    hooks = value.get("hooks")
    if hooks is None and not enable:
        return False
    if hooks is None:
        hooks = {}
        value["hooks"] = hooks
    if not isinstance(hooks, dict):
        raise RuntimeError(f"{path}: `hooks` must be a JSON object")
    changed = False
    for event in events(runtime):
        groups = hooks.get(event)
        if groups is None and not enable:
            continue
        if groups is None:
            groups = []
            hooks[event] = groups
        if not isinstance(groups, list):
            raise RuntimeError(f"{path}: `hooks.{event}` must be a JSON array")
        kept = [group for group in groups if not is_owned_group(group)]
        if enable:
            kept.append({"hooks": [hook_for(event, runtime)]})
        if kept != groups:
            hooks[event] = kept
            changed = True
        if not kept:
            hooks.pop(event, None)
            changed = True
    if not hooks:
        value.pop("hooks", None)
    if changed:
        atomic_json(path, value, dry_run)
    return changed


def opencode_plugin() -> Path:
    return home() / ".config" / "opencode" / "plugins" / "mrcall-memory.ts"


def opencode_enabled() -> bool:
    active = opencode_plugin()
    source = opencode_adapter()
    return active.is_symlink() and active.resolve(strict=False) == source.resolve(strict=False)


def mutate_opencode(enable: bool, dry_run: bool) -> bool:
    active = opencode_plugin()
    source = opencode_adapter()
    if enable:
        if not source.exists():
            raise RuntimeError(f"memory OpenCode plugin is not installed: {source}")
        if active.exists() or active.is_symlink():
            if opencode_enabled():
                return False
            raise RuntimeError(f"refusing to replace foreign OpenCode plugin: {active}")
        if not dry_run:
            active.parent.mkdir(parents=True, exist_ok=True)
            active.symlink_to(source)
        return True
    if opencode_enabled():
        if not dry_run:
            active.unlink()
        return True
    return False


def installed(runtime: str) -> bool:
    if runtime == "opencode":
        return opencode_adapter().exists()
    return recall_entry().exists()


def any_registered() -> bool:
    return bool(registered_events("claude")) or bool(registered_events("codex")) or opencode_enabled()


def write_flag(dry_run: bool) -> None:
    """Writes the activation time only when the flag is absent (task B3): a staged activation
    (Claude Code and OpenCode now, Codex days later) must keep the FIRST client's own activation
    time, never move it forward on a later `recall on` for another client -- the importer marks
    a message `open` only when it is newer than this time, so rewriting it on every `recall on`
    would turn every message imported in between, and every message of a client not yet
    imported through a hook, into `imported` rather than `open`."""
    if dry_run or flag_path().exists():
        return
    flag_path().parent.mkdir(parents=True, exist_ok=True)
    flag_path().write_text(
        datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds") + "\n",
        encoding="utf-8",
    )


def remove_flag(dry_run: bool) -> None:
    if dry_run:
        return
    flag_path().unlink(missing_ok=True)


def state() -> dict[str, object]:
    """Per client: what is registered, installed and left for the operator.

    Shape:
        {"claude": {"installed": bool, "registered_events": [...],
                     "expected_events": [...], "enabled": bool, "todo": [...],
                     "retention": {...}},
         "codex": {same shape},
         "opencode": {"installed": bool, "enabled": bool, "todo": [...], "retention": {...}},
         "activation_flag": <ISO time string> or None}

    `recall status` (owned by the core command) renders this; this function
    only establishes the facts, and never changes a client setting. `retention`
    (task B6, a plan deliverable) is read from each client's own settings.
    """
    result: dict[str, object] = {}
    for runtime in ("claude", "codex"):
        present = registered_events(runtime)
        expected = set(events(runtime))
        todo: list[str] = []
        if runtime == "codex" and present:
            todo.append(
                "trust the kit's hook definitions once in Codex "
                "(start the TUI, choose \"Trust all and continue\", or /hooks -> review)"
            )
        result[runtime] = {
            "installed": installed(runtime),
            "registered_events": sorted(present),
            "expected_events": sorted(expected),
            "enabled": present == expected,
            "todo": todo,
            "retention": retention(runtime),
        }
    result["opencode"] = {
        "installed": installed("opencode"),
        "enabled": opencode_enabled(),
        "todo": [],
        "retention": retention("opencode"),
    }
    result["activation_flag"] = (
        flag_path().read_text(encoding="utf-8").strip() if flag_path().exists() else None
    )
    return result


def main(argv: list[str]) -> int:
    # "unregister" is accepted as an alias for "off", for uninstall.sh to call
    # uniformly with the scope-guard/verification-warnings registration scripts.
    parser = argparse.ArgumentParser(prog="recall", description=__doc__)
    parser.add_argument("action", choices=("on", "off", "unregister"))
    parser.add_argument("clients", nargs="*", choices=CLIENTS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    enable = args.action == "on"
    held = [name for name in NAMED_ONLY if enable and not args.clients]
    targets = args.clients or [name for name in CLIENTS if name not in held]
    try:
        for runtime in targets:
            if enable and not installed(runtime):
                raise RuntimeError(f"memory for {runtime} is not installed")
            if runtime == "opencode":
                mutate_opencode(enable, args.dry_run)
            else:
                mutate_json(runtime, enable, args.dry_run)
        if enable:
            write_flag(args.dry_run)
        elif not any_registered():
            remove_flag(args.dry_run)
        verb = "would enable" if args.dry_run and enable else "would disable" if args.dry_run else "enabled" if enable else "disabled"
        print(f"memory for {', '.join(targets)}: {verb}")
        for name in held:
            print(f"memory for {name}: left as it is; `recall on {name}` activates it by name")
        return 0
    except RuntimeError as exc:
        print(f"recall: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
