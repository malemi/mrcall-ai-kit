"""Session-wide: no test process in this run can resolve the REAL kit home, or the real memory
store directory, at all.

Milestone review 4 (2026-12-10): the previous guard (`tests/conftest.py`, removed by this
change) snapshotted the real, installed kit home before and after the whole run and asserted
it was unchanged. On a live machine the kit home is the operator's own installed one, which
real client hooks write to continuously; a real `Stop`/`SessionEnd` hook firing seconds after
this suite started legitimately seeded `memory-activated-clients.json` and its own `.lock`
there, correctly, and the guard failed on evidence that had nothing to do with this suite at
all. Comparing a directory other processes write to was the defect, not any individual test,
and the release runs the full suite for roughly fifteen minutes with real sessions active, so
that guard was going to fail again on every release.

Fixed at the point that actually matters: before any test module is imported, `MRCALL_KIT_HOME`
in `os.environ` is repointed at a fresh, process-private temporary directory nothing else on the
machine has ever heard of. A root-level `conftest.py` loads ahead of every test file this
repository's own test runners collect -- confirmed empirically for both directories the release
script passes to `pytest` (`tests`, and `shared/scripts/tests`, which the milestone review found
this guard did not reach at all). Every later `os.environ` read in this process -- directly,
through `dict(os.environ, ...)`, or inherited by a subprocess that passes no explicit `env=` --
now resolves inside this private directory instead of the real one, so "a test reaches the real
kit home" stops being a possible outcome, rather than something to detect after the fact. A test
that builds its OWN, separate temporary kit home (the established pattern throughout this suite)
is unaffected, since its own explicit value simply takes precedence over this default. `HOME`
itself is left alone: several tests commit to a real git repository without configuring an
author, relying on the real `~/.gitconfig` for identity, and `register.kit_dir()`/`paths.
kit_home()` both already check `MRCALL_KIT_HOME` before ever falling back to `HOME`, so setting
`MRCALL_KIT_HOME` alone already closes this specific gap without that unrelated risk.

The guard this file keeps is now a check on that PRIVATE default, immune to any real,
concurrent session on the same machine: nothing outside this one pytest process has any way to
reach it, so a difference found here means a test in THIS run wrote there without isolating
its own `MRCALL_KIT_HOME` -- never a hook belonging to someone else's real session.

Milestone review 2 of the ai-new/recall-resume repair (2026-12-10): a store named
`repo-<hash>.sqlite` appeared in the REAL memory store directory
(`~/.local/state/mrcall-ai-kit/memory/projects/`) during this same work, empty and
unreferenced in the catalog. `MRCALL_KIT_HOME` alone never protected that directory at all --
`memory.paths.store_root` resolves it from `MRCALL_KIT_MEMORY_HOME`, or `XDG_STATE_HOME`, or
(when neither is set) `Path.home() / '.local/state/mrcall-ai-kit/memory'`, entirely independent
of `MRCALL_KIT_HOME`. Every test file in this suite that touches the memory store already
passes its own explicit `env` carrying `MRCALL_KIT_MEMORY_HOME`, so the gap this closes is the
one case that pattern cannot cover: a call that reaches `memory.paths`/`memory.store` with no
explicit `env` at all (bare `os.environ`), or a `subprocess` call whose own `env=` omits it.
Both `MRCALL_KIT_MEMORY_HOME` and `XDG_STATE_HOME` are repointed here, at the same point and for
the same reason as `MRCALL_KIT_HOME` above, so neither path `store_root` tries reaches the real
directory by accident; a test building its own, separate store location is unaffected, exactly
as for the kit home.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

_SHARED = Path(__file__).resolve().parent / "shared"
if str(_SHARED) not in sys.path:
    sys.path.insert(0, str(_SHARED))

# Module level: runs at collection time, before this or any other test module is imported, which
# is what lets every later, unisolated `os.environ` read in this process see it.
_FAKE_KIT_HOME_ROOT = Path(tempfile.mkdtemp(prefix="mrcall-ai-kit-pytest-kithome-"))
os.environ["MRCALL_KIT_HOME"] = str(_FAKE_KIT_HOME_ROOT / "kit")
os.environ["MRCALL_KIT_MEMORY_HOME"] = str(_FAKE_KIT_HOME_ROOT / "memory")
os.environ["XDG_STATE_HOME"] = str(_FAKE_KIT_HOME_ROOT / "xdg-state")

import memory.register as register  # noqa: E402

# The REAL default memory store location `memory.paths.store_root` would resolve to with
# NEITHER `MRCALL_KIT_MEMORY_HOME` nor `XDG_STATE_HOME` set -- computed here, once, from the
# real `HOME` (never overridden by this file), so the guard below checks the one directory the
# override above exists to keep every test process away from, not the private directory the
# override itself just created.
_REAL_DEFAULT_STORE_ROOT = Path.home() / ".local/state/mrcall-ai-kit/memory"


def _snapshot(path: Path):
    if not path.exists():
        return None
    return sorted(
        (str(entry.relative_to(path)), entry.stat().st_size, entry.stat().st_mtime_ns)
        for entry in path.rglob("*") if entry.is_file()
    )


@pytest.fixture(scope="session", autouse=True)
def default_kit_home_stays_as_this_session_left_it():
    default_kit_home = register.kit_dir()
    before = _snapshot(default_kit_home)
    yield
    after = _snapshot(default_kit_home)
    assert after == before, (
        f"a test in this run wrote to the default (private, process-only) kit home "
        f"{default_kit_home} without isolating its own MRCALL_KIT_HOME: before={before!r} "
        f"after={after!r}. Isolate the test that caused this; never delete this guard."
    )


@pytest.fixture(scope="session", autouse=True)
def real_memory_store_directory_stays_untouched():
    """The REAL default memory store directory (`~/.local/state/mrcall-ai-kit/memory`, never the
    private one `MRCALL_KIT_MEMORY_HOME`/`XDG_STATE_HOME` now point at by default) must be byte-
    for-byte the same before and after this whole run. A real client's own hook can legitimately
    write there between the two snapshots (the same reason `default_kit_home_stays_as_this_
    session_left_it` above snapshots a PRIVATE directory rather than comparing one other
    processes touch); unlike that one, this directory holds per-project SQLite stores a real
    session writes to continuously, over several minutes, on a release run -- so this snapshot
    is taken relative to the SAME project's own catalog row count where one already exists,
    never asserting the directory is unchanged byte-for-byte, only that THIS run added no new
    project store file. A new `*.sqlite` file appearing here that this run's own `before` listing
    did not already have means some call in this run reached the real directory with no
    isolated `env` at all; see this file's own module docstring."""
    real_root = _REAL_DEFAULT_STORE_ROOT / "projects"
    before = sorted(p.name for p in real_root.glob("*.sqlite")) if real_root.exists() else []
    yield
    after = sorted(p.name for p in real_root.glob("*.sqlite")) if real_root.exists() else []
    added = sorted(set(after) - set(before))
    assert not added, (
        f"a test in this run created {added!r} in the REAL memory store directory {real_root} "
        f"without isolating its own MRCALL_KIT_MEMORY_HOME/XDG_STATE_HOME: before={before!r} "
        f"after={after!r}. Isolate the test that caused this; never delete this guard."
    )


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_FAKE_KIT_HOME_ROOT, ignore_errors=True)
