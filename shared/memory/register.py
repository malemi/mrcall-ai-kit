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
import contextlib
import datetime
import fcntl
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
# where the Stop boundary alone would wait too long. Codex is not given this event at all: its
# own PostToolUse output field for a mid-turn addition is not yet observed native, so registering
# it would only cost a hook call per tool use for no effect; its checkpoint request still reaches
# it at the Stop boundary, already registered below.
#
# Milestone review of M3, round 2, finding R1: PostToolUse used to be registered
# unconditionally, on the claim that its per-call cost "when nothing is due" was about 7ms. That
# figure was measured in-process, leaving out the interpreter start and this script's own module
# imports; measured the way Claude Code actually runs the hook (a fresh subprocess), the real
# cost is about 0.10-0.12s even with the mid-turn request off -- and the request IS off by
# default (`checkpoint.CLAUDE_POSTTOOLUSE_OPT_IN_ENV`, after two real trials found the real API
# refusing the turn outright when it fired). Registering a hook that pays that cost on every
# tool call of every session for no effect is not justified, so `claude_events()` below now
# names PostToolUse only when that same opt-in is already on at the moment `recall on claude`
# runs -- a default installation registers nothing for it and pays nothing per tool call. The
# variable
# name below MUST stay identical to `checkpoint.CLAUDE_POSTTOOLUSE_OPT_IN_ENV`
# (`tests/test_memory_core.py::RegisterPostToolUseOptInTests` guards the two staying in sync).
_CLAUDE_POSTTOOLUSE_OPT_IN_ENV = "MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT"
_CLAUDE_BASE_EVENTS = ("Stop", "StopFailure", "SessionEnd", "SessionStart", "PreCompact")
CODEX_EVENTS = ("Stop", "SessionEnd", "SessionStart")


def _claude_posttooluse_opt_in() -> bool:
    return os.environ.get(_CLAUDE_POSTTOOLUSE_OPT_IN_ENV, "").strip().lower() == "on"


def claude_events() -> tuple[str, ...]:
    if _claude_posttooluse_opt_in():
        return _CLAUDE_BASE_EVENTS + ("PostToolUse",)
    return _CLAUDE_BASE_EVENTS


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
        return claude_events()
    if runtime == "codex":
        return CODEX_EVENTS
    raise ValueError(runtime)


def command(event: str, runtime: str) -> str:
    # Review A1: the registered command must never be able to report a blocking exit status to
    # the client, whatever happens to the script it names -- missing (an interrupted uninstall,
    # or a bare `rm` of the entry point by hand), unreadable, or an older revision that does not
    # even recognise the `hook` subcommand (`MRCALL_KIT_HOME` symlinked into a checkout later
    # checked out to a commit before this feature existed). None of that is something the script
    # itself can defend against once invoked -- `python3` can fail to find or parse the file
    # before a single line of `session_recall.py`'s own code (its own "a hook entry always exits
    # 0" contract, `run_hook_entry`) ever runs. The one place that is always true regardless is
    # the shell this whole string already runs under (both clients' own generic "command" hooks
    # are shell commands, confirmed by the existing quoting here): `; exit 0` forces the overall
    # exit status to 0 no matter what the command before it did, while leaving its stdout -- the
    # `{"decision": "block", ...}` JSON a due checkpoint still needs to print -- untouched, since
    # it is still the first (and only) command actually run. `is_owned_command` below still
    # matches this exact prefix, so ownership detection (and so `recall off`/uninstall) is
    # unaffected.
    return f'python3 "{recall_entry()}" hook {event} --client {runtime}; exit 0'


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


# Review A1: every registered hook gets an explicit timeout now, not only SessionEnd -- a hang
# (never covered by `command()`'s own `; exit 0`, which only ever runs once the command in
# front of it has actually returned) is the one failure mode that trick cannot defend against,
# and both clients already accept a generic "timeout" field on any hook entry the same way
# (`shared/scripts/scope_guard_register.py`'s own precedent: "timeout": 10 on PreToolUse/
# MessageDisplay/SessionEnd alike, and docs/memory.md's own "Hook trust" row already lists
# "timeout" as one of the fields Codex hashes for every hook definition, generically). 15
# seconds is comfortably above the store's own busy-wait (`store._busy_connect`'s 10s
# `busy_timeout`, the slowest real case this hook can hit, B1) plus the hook's own ~1s import
# budget, so an ordinary call -- near a second on this machine's largest files (docs/memory.md,
# "Cost") -- is never at risk of being cut short by this.
GENERIC_HOOK_TIMEOUT_SECONDS = 15


def hook_for(event: str, runtime: str) -> dict[str, object]:
    hook: dict[str, object] = {"type": "command", "command": command(event, runtime)}
    # Claude Code gives a SessionEnd hook about 1.4s (probe,
    # memory-probes-20261207/claude/NOTES.txt); Codex caps SessionEnd at 3s
    # regardless of what is asked (probe, .../codex/FINDINGS.txt Q2 EXTRA SRC).
    # Both leave headroom for the hook's own one-second import budget. Kept at its own, tighter
    # value -- dictated by the client's own cap on this specific event, not by the generic
    # budget above -- rather than widened to GENERIC_HOOK_TIMEOUT_SECONDS.
    hook["timeout"] = 1 if event == "SessionEnd" else GENERIC_HOOK_TIMEOUT_SECONDS
    return hook


# M4 (task item 4, "Fix while there"): Codex's own PascalCase hook event name, as the camelCase
# `hooks.json` registers it, mapped to the snake_case name Codex's OWN `trusted_hash` key uses
# (`~/.codex/config.toml`'s `[hooks.state."<hooks file>:<event>:<group>:<index>"]`). Confirmed
# against a real `config.toml`/`hooks.json` pair on this machine: the kit's registered `Stop`,
# `SessionEnd` and `SessionStart` hooks there key as `stop`, `session_end` and `session_start`.
# Only the three events `CODEX_EVENTS` actually registers for Codex are named; a future addition
# would need its own entry here too.
_CODEX_EVENT_SNAKE_CASE = {
    "Stop": "stop",
    "SessionEnd": "session_end",
    "SessionStart": "session_start",
}


def codex_hooks_path() -> Path:
    return codex_home() / "hooks.json"


def _codex_trust_table() -> dict[str, object]:
    """The raw `[hooks.state]` table of Codex's own `~/.codex/config.toml`, read read-only and
    never written by this module (docs/memory.md, "Install and activate": "The kit never writes
    Codex's own hook-trust state"). `{}` when the file is absent, unreadable, or carries no such
    table at all -- advisory only, so a missing or foreign file is silently nothing to report,
    never a raised error."""
    import tomllib
    try:
        data = tomllib.loads((codex_home() / "config.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return {}
    state = hooks.get("state")
    return state if isinstance(state, dict) else {}


def _owned_hook_location(runtime: str, event: str) -> "tuple[int, int] | None":
    """`(group_index, hook_index)` of the kit's OWN hook inside `event`'s own list of groups in
    `runtime`'s hooks file, located by content (`is_owned_group`'s own test, and a `command`
    match against the exact entry `_owned_hook_in_group` already extracts) -- never assumed to
    sit at `0, 0`. Milestone review 1, finding 3: `mutate_json` appends the kit's own group
    AFTER every group already present for that event, so a foreign hook the kit itself also
    registers in the same file (the scope guard's own `SessionEnd`, `auto_av`'s own `Stop`) can
    push the kit's group to index 1 or later; a fixed `0:0` would then read THAT foreign group's
    own trust entry and report it as the kit's. `None` when this event has no owned group in
    the file at all."""
    value = read_json(settings_path(runtime))
    hooks = value.get("hooks", {})
    if not isinstance(hooks, dict):
        return None
    groups = hooks.get(event)
    if not isinstance(groups, list):
        return None
    for group_index, group in enumerate(groups):
        owned = _owned_hook_in_group(group)
        if owned is None:
            continue
        hook_list = group.get("hooks") if isinstance(group, dict) else None
        if isinstance(hook_list, list):
            for hook_index, item in enumerate(hook_list):
                if item is owned:
                    return group_index, hook_index
        return group_index, 0
    return None


def codex_trust(events_to_check: "tuple[str, ...] | None" = None) -> dict[str, object]:
    """Whether the operator has trusted the kit's own Codex hook definitions, read from Codex's
    own `config.toml` (never written here). The kit's own hook's actual position within its own
    event -- never assumed to be group 0, hook 0 -- is located first (`_owned_hook_location`,
    milestone review 1, finding 3), then that one composite key is read; this never computes or
    compares a hash itself, because how Codex derives its own `trusted_hash` from a hook's
    definition is not established (docs/memory.md: "current definition match not verified").

    Returns `{"entries": {event: {"trusted_hash": str|None, "enabled": bool}}, "missing": [...],
    "disabled": [...]}`: `missing` names an event in `events_to_check` (default `CODEX_EVENTS`)
    with no owned group registered at all, or none at the key its own located position names;
    `disabled` names one whose own entry sets `enabled = false` (Codex's own `config.toml` makes
    this field optional per entry, defaulting to trusted and on when absent -- a real `config.
    toml` on this machine has shown an entry with no `enabled` key sitting beside one that
    explicitly sets `enabled = false`, confirming the field is genuinely per-entry rather than
    file-wide)."""
    events_to_check = events_to_check if events_to_check is not None else CODEX_EVENTS
    table = _codex_trust_table()
    hooks_path = str(codex_hooks_path())
    entries: dict[str, object] = {}
    missing: list[str] = []
    disabled: list[str] = []
    for event in events_to_check:
        snake = _CODEX_EVENT_SNAKE_CASE.get(event)
        location = _owned_hook_location("codex", event) if snake else None
        if location is None:
            missing.append(event)
            continue
        group_index, hook_index = location
        key = f"{hooks_path}:{snake}:{group_index}:{hook_index}"
        row = table.get(key)
        if not isinstance(row, dict):
            missing.append(event)
            continue
        enabled = row.get("enabled", True) is not False
        entries[event] = {"trusted_hash": row.get("trusted_hash"), "enabled": enabled}
        if not enabled:
            disabled.append(event)
    return {"entries": entries, "missing": missing, "disabled": disabled}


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


def _owned_hook_in_group(group: object) -> dict[str, object] | None:
    """The kit's own hook entry inside an owned group, or `None`. `is_owned_group` already
    confirms one exists; this is the one place that actually reads it back out, for comparing
    its own `command`/`timeout` against what this version would register right now."""
    if not isinstance(group, dict):
        return None
    hooks = group.get("hooks")
    if not isinstance(hooks, list):
        return None
    for item in hooks:
        if isinstance(item, dict) and is_owned_command(item.get("command")):
            return item
    return None


def current_events(runtime: str) -> set[str]:
    """Review finding 2: a registered event whose own stored hook entry is the kit's (matches
    `is_owned_group`) but whose `command`/`timeout` no longer equals what `hook_for(event,
    runtime)` would write today -- an old form left over from before this version's own fix
    (the trailing `; exit 0`, or a timeout an earlier version never set) -- must not be reported
    the same as a genuinely current one. `registered_events` alone cannot tell the two apart: it
    only asks whether SOME owned command is present under this event, by prefix, which the old
    and the new form share equally. This asks the stronger question, event by event.

    Iterates `registered_events(runtime)` -- what is ACTUALLY present in the file -- never
    `events(runtime)`, the set THIS process's own current environment would expect: an event
    registered under a different environment (Claude's own PostToolUse, present only when the
    mid-turn opt-in was set at `recall on claude` time) would otherwise never be checked at all
    here, and so would be reported `stale` by `state()` below even when its own command/timeout
    are, in fact, perfectly current -- the same confusion review round 2's own finding 2 names
    for the upgrade path, now kept out of the read path too."""
    value = read_json(settings_path(runtime))
    hooks = value.get("hooks", {})
    if not isinstance(hooks, dict):
        return set()
    found = set()
    for event in registered_events(runtime):
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        expected = hook_for(event, runtime)
        for group in groups:
            owned = _owned_hook_in_group(group)
            if owned is not None and owned.get("command") == expected.get("command") and \
                    owned.get("timeout") == expected.get("timeout"):
                found.add(event)
                break
    return found


def refresh_registered_commands(runtime: str, dry_run: bool) -> bool:
    """Review round 2, finding 2: upgrades ONLY the `command`/`timeout` of each event this
    runtime ALREADY has one of the kit's own groups under, to whatever `hook_for` would write
    right now -- never adds or removes an event, and never consults `events(runtime)` OR
    `registered_events(runtime)` (both of which depend on the CALLING process's own
    environment, e.g. Claude's mid-turn `PostToolUse` opt-in: `events()` only ever NAMES
    `PostToolUse` when the opt-in is set in THIS process, and `registered_events()` only ever
    CHECKS a key that `events()` names, so either one would silently skip a `PostToolUse` entry
    that is genuinely still in the file while this process's own opt-in happens to be off) to
    decide the set of events to touch at all. Scanning every key `hooks` itself actually holds
    -- the exact same reason `mutate_json`'s own loop already scans `set(hooks) | expected`,
    never `expected` alone -- is what lets an unrelated install (no opt-in set) still find and
    refresh an opted-in `PostToolUse` hook instead of leaving it untouched by accident or,
    through the OLDER upgrade path this replaces (`recall on RUNTIME`, which re-derives the
    whole event SET from the same environment), removing it outright. `opencode` has no
    per-event command/timeout to refresh at all (its own group is a single symlink,
    `mutate_opencode`'s own concern); this is always a no-op for it. Returns whether anything
    actually changed."""
    if runtime == "opencode":
        return False
    path = settings_path(runtime)
    value = read_json(path)
    hooks = value.get("hooks")
    if not isinstance(hooks, dict):
        return False
    changed = False
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            continue
        expected = hook_for(event, runtime)
        for group in groups:
            owned = _owned_hook_in_group(group)
            if owned is None:
                continue
            if owned.get("command") != expected.get("command") or owned.get("timeout") != expected.get("timeout"):
                owned["command"] = expected["command"]
                owned["timeout"] = expected["timeout"]
                changed = True
    if changed:
        atomic_json(path, value, dry_run)
    return changed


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
    expected = set(events(runtime))
    # Milestone review of M3, round 2, finding R1: Claude's own `events()` now depends on the
    # mid-turn opt-in's CURRENT value, so a PostToolUse entry registered by an earlier `recall
    # on claude` run -- made while the opt-in was on -- must still be found and removed here even
    # though it is no longer in `expected`; iterating only over `expected`, as before, would
    # leave it registered forever once the opt-in is turned back off. Scanning every event
    # `hooks` already holds, not only `expected`, covers that removal the same way this loop
    # already leaves a foreign (non-kit) hook on an unrelated event name untouched.
    for event in set(hooks) | expected:
        groups = hooks.get(event)
        want = enable and event in expected
        if groups is None and not want:
            continue
        if groups is None:
            groups = []
            hooks[event] = groups
        if not isinstance(groups, list):
            raise RuntimeError(f"{path}: `hooks.{event}` must be a JSON array")
        kept = [group for group in groups if not is_owned_group(group)]
        if want:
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


def active_clients() -> list[str]:
    """Review finding 2: which clients already have the kit's own memory hooks/plugin
    registered right now, regardless of whether that registration is current -- the one
    question `install.sh` needs to decide whether an install or an update should re-run
    registration for a client, refreshing its own command string in place (`mutate_json`
    already does that unconditionally whenever `enable=True` runs again; nothing here changes
    a client's configuration itself)."""
    found = []
    if registered_events("claude"):
        found.append("claude")
    if registered_events("codex"):
        found.append("codex")
    if opencode_enabled():
        found.append("opencode")
    return found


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


def activated_clients_path() -> Path:
    return kit_dir() / "memory-activated-clients.json"


def read_activated_clients() -> dict[str, bool]:
    """`recall on CLIENT`/`recall off CLIENT` record THAT client here, and
    `seed_activated_clients` below fills in any client still absent the first time a
    write-capable path runs, so a reader can tell "on" from "off" from "not decided yet" for
    each client without ever reading a client's own current registration or this project's
    store as evidence of its activation (milestone review 2, 2026-12-09, finding 1: every
    import fills a project's store from every client's own session files regardless of whether
    that client's hooks were ever registered, so a store holding a session is not evidence a
    hook was ever on). A client absent here has not yet been reached by a hook entry, `recall
    on`/`recall off`, or `recall import` since this record began existing on this machine; the
    startup health check (`slices._registration_losses`) reports nothing at all for it until
    one of those runs."""
    try:
        value = read_json(activated_clients_path())
    except RuntimeError:
        return {}
    return {name: bool(value[name]) for name in CLIENTS if name in value}


@contextlib.contextmanager
def _locked_activated_clients():
    """Milestone review 3 (2026-12-09), N3 (the reviewer's own unreproduced race): a first-ever
    seed from a hook (`seed_activated_clients`, below) and an explicit `recall on X`/`off X`
    (`_write_activated_clients`, right below this) each read the whole record, modify their own
    part of it, and write the whole thing back; without serialising the two, a seed that reads
    the file BEFORE a concurrent `recall on X` has written its own change, then writes AFTER,
    would overwrite that change with its own, now-stale copy -- a lost update, not merely a
    torn write (`atomic_json`'s own rename already rules out a torn write on its own). Locked
    on a SEPARATE lock-file path, never the JSON file itself: `atomic_json` replaces that file
    by rename on every write, so a lock held on the path, rather than the still-open file
    descriptor behind it, could end up locking a file nothing points at any more."""
    path = activated_clients_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.parent / (path.name + ".lock")
    with open(lock_path, "a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _write_activated_clients(clients: list[str], on: bool, dry_run: bool) -> None:
    if dry_run:
        return
    with _locked_activated_clients():
        path = activated_clients_path()
        value = read_json(path) if path.exists() else {}
        changed = False
        for name in clients:
            if value.get(name) is not on:
                value[name] = on
                changed = True
        if changed:
            atomic_json(path, value, dry_run)


def record_activated_clients(clients: list[str], dry_run: bool) -> None:
    _write_activated_clients(clients, True, dry_run)


def clear_activated_clients(clients: list[str], dry_run: bool) -> None:
    _write_activated_clients(clients, False, dry_run)


def seed_activated_clients(dry_run: bool = False) -> None:
    """Milestone review 2 (2026-12-09), finding 1's own repair: fills in, for each client ABSENT
    from the per-client record, that one client's CURRENT registration (fully registered ->
    `True`, otherwise -> `False`) -- never a project's store, which is not evidence of
    activation at all. A client already present keeps its own recorded value untouched; this
    never overwrites an explicit `recall on`/`recall off` or a previous seed.

    Called only from a path that already writes -- a hook entry (`session_recall.py::_do_hook`),
    `recall on`/`recall off` (`main`, below, before it processes its own targets, so a client
    this call does not name gets seeded from its own current state too), and `recall import`
    (`session_recall.py::cmd_import`) -- never from the read-only startup health check itself.

    Locked against `_write_activated_clients` (N3, `_locked_activated_clients`'s own comment)
    so a concurrent `recall on X` never loses its own write to this one, or the reverse."""
    activated = read_activated_clients()
    missing = [name for name in CLIENTS if name not in activated]
    if not missing:
        return
    with _locked_activated_clients():
        path = activated_clients_path()
        value = read_json(path) if path.exists() else {}
        changed = False
        for name in missing:
            if name in value:
                continue
            seed = opencode_enabled() if name == "opencode" else registered_events(name) == set(events(name))
            value[name] = seed
            changed = True
        if changed:
            atomic_json(path, value, dry_run)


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

    `enabled` (review finding 2) is false whenever a registered event's own owned hook is a
    STALE form -- present (`registered_events`, by prefix) but not matching what `hook_for`
    would write today (`current_events`, exact command/timeout) -- never reported as healthy
    just because the kit's own prefix is there. `todo` then names the exact fix: re-run `recall
    on RUNTIME`, which `mutate_json` already rewrites the owned group with, in place, foreign
    hooks untouched.
    """
    result: dict[str, object] = {}
    for runtime in ("claude", "codex"):
        present = registered_events(runtime)
        current = current_events(runtime)
        expected = set(events(runtime))
        stale = present - current
        todo: list[str] = []
        if stale:
            todo.append(
                f"the {runtime} hook definition for {', '.join(sorted(stale))} is an older form; "
                f"run `recall on {runtime}` to upgrade it in place"
            )
        if runtime == "codex" and present:
            # M4 (task item 4, "Fix while there"): read Codex's own hook-trust state
            # (`~/.codex/config.toml`'s `[hooks.state...]`) for every event actually registered
            # (`present`, not the fixed `CODEX_EVENTS`, so an event this run does not expect --
            # already reported `stale` above -- is not ALSO reported as never trusted). The
            # reminder clears once every one of them has a trust entry at all; it is never
            # reported as a confirmed MATCH, since how Codex derives `trusted_hash` from a hook's
            # own definition is not established here.
            trust = codex_trust(tuple(sorted(present)))
            if trust["missing"]:
                todo.append(
                    "trust the kit's hook definitions once in Codex for "
                    + ", ".join(trust["missing"])
                    + " (start the TUI, choose \"Trust all and continue\", or /hooks -> review)"
                )
            else:
                todo.append("trust present, current definition match not verified")
            if trust["disabled"]:
                todo.append(
                    "Codex has the trusted hook for " + ", ".join(sorted(trust["disabled"]))
                    + " disabled (its own config.toml sets enabled = false); re-enable it there, "
                    "e.g. with /hooks, or it will not run"
                )
            if stale:
                todo.append(
                    "re-running `recall on codex` changes the hashed hook definition Codex "
                    "trusted before, so it must be trusted again there too"
                )
        result[runtime] = {
            "installed": installed(runtime),
            "registered_events": sorted(present),
            "expected_events": sorted(expected),
            "enabled": present == expected and not stale,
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
        seed_activated_clients(args.dry_run)
        for runtime in targets:
            if enable and not installed(runtime):
                raise RuntimeError(f"memory for {runtime} is not installed")
            if runtime == "opencode":
                mutate_opencode(enable, args.dry_run)
            else:
                mutate_json(runtime, enable, args.dry_run)
        if enable:
            write_flag(args.dry_run)
            record_activated_clients(targets, args.dry_run)
        else:
            clear_activated_clients(targets, args.dry_run)
            if not any_registered():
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
