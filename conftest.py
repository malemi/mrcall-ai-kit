"""Session-wide: no test process in this run can resolve the REAL kit home at all.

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

import memory.register as register  # noqa: E402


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


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_FAKE_KIT_HOME_ROOT, ignore_errors=True)
