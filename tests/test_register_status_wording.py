#!/usr/bin/env python3
"""`status` for both the scope guard and verification-warnings registers must
say plainly that it reports what the kit registered, not what the client
loaded — no static check from outside the client can tell the two apart."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCOPE_GUARD_REGISTER = ROOT / "shared" / "scripts" / "scope_guard_register.py"
VERIFICATION_WARNINGS_REGISTER = ROOT / "shared" / "scripts" / "verification_warnings_register.py"
NOTE = "reports what the kit registered, not what the client loaded"


class RegisterStatusWordingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def status(self, script: Path, runtime: str) -> str:
        result = subprocess.run(
            ["python3", str(script), runtime, "status"],
            env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"},
            text=True, capture_output=True, check=True,
        )
        return result.stdout.strip()

    def test_scope_guard_status_states_registration_not_loading(self) -> None:
        self.assertIn(NOTE, self.status(SCOPE_GUARD_REGISTER, "claude"))

    def test_verification_warnings_status_states_registration_not_loading(self) -> None:
        self.assertIn(NOTE, self.status(VERIFICATION_WARNINGS_REGISTER, "claude"))


if __name__ == "__main__":
    unittest.main()
