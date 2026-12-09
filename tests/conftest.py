"""Session-wide guard: the real kit home is read-only for this whole test run.

Milestone review 3 (2026-12-09), finding 1: a test fixture that isolated `CODEX_HOME` and
`MRCALL_KIT_MEMORY_HOME` but not `MRCALL_KIT_HOME` let `register.seed_activated_clients` (a
write path a later round added) write a real per-client activation record into the maintainer's
own real kit home, recording Codex as off even though it is genuinely registered there. Each
individual test fixture that could reach that path is isolated directly (its own comment names
this review); this fixture is the independent backstop that catches a FUTURE one before it ever
reaches the operator's own machine, regardless of which test introduces it.

Snapshots the real kit home's own file list, size and mtime once, before any test in this
session runs (`register.kit_dir()`, read from the real environment this whole process started
with, before any individual test's own `os.environ` mutation), and once more after every test
has finished, failing loudly the moment anything differs.
"""
import sys
from pathlib import Path

import pytest

_SHARED = Path(__file__).resolve().parents[1] / "shared"
if str(_SHARED) not in sys.path:
    sys.path.insert(0, str(_SHARED))
import memory.register as register  # noqa: E402

# Captured at collection time, before any test fixture has had a chance to mutate os.environ.
_REAL_KIT_HOME = register.kit_dir()


def _snapshot(path: Path):
    if not path.exists():
        return None
    return sorted(
        (str(entry.relative_to(path)), entry.stat().st_size, entry.stat().st_mtime_ns)
        for entry in path.rglob("*") if entry.is_file()
    )


@pytest.fixture(scope="session", autouse=True)
def real_kit_home_stays_untouched():
    before = _snapshot(_REAL_KIT_HOME)
    yield
    after = _snapshot(_REAL_KIT_HOME)
    assert after == before, (
        f"a test in this run created or changed something under the real kit home "
        f"{_REAL_KIT_HOME}: before={before!r} after={after!r}. Isolate the test that caused "
        f"this (set MRCALL_KIT_HOME to a temporary directory in its own env/os.environ), never "
        f"delete this guard."
    )
