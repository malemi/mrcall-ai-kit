import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "shared/scripts/session_recall.py"


class RecallCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root = base / "corpus"
        self.root.mkdir()
        self.index = base / "private/recall.sqlite"
        self.manifest = base / "manifest.json"
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@localhost")
        self.git("commit", "-q", "--allow-empty", "-m", "Fixture")
        self.paths = ["docs/decision.md", "history/session.jsonl"]
        doc, history = (self.root / p for p in self.paths)
        doc.parent.mkdir()
        history.parent.mkdir()
        doc.write_text("Old setting: relay_mode uses amber.\n\nCorrection: relay_mode uses blue.\n")
        history.write_text(json.dumps({
            "type": "user", "message": {"role": "user", "content": "Select blue for relay_mode."},
            "sessionId": "session", "uuid": "fixture-turn", "timestamp": "2026-01-02T00:00:00Z"
        }) + "\n")
        self.secret = base / "excluded"
        self.secret.write_text("outside_unique_marker")
        self.freeze()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], text=True).strip()

    def freeze(self):
        self.manifest.write_text(json.dumps(dict(
            project="fixture", revision=self.git("rev-parse", "HEAD"),
            sources=[dict(path=p, sha256=hashlib.sha256((self.root / p).read_bytes()).hexdigest(),
                          kind="claude-jsonl" if p.endswith("jsonl") else "markdown") for p in self.paths]
        )))
        self.digest = hashlib.sha256(self.manifest.read_bytes()).hexdigest()

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, CLI, "--root", self.root, "--index", self.index, *args],
                                text=True, capture_output=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result.stdout + result.stderr

    def build(self, ok=True):
        return self.cli("--build-manifest", self.manifest, "--manifest-sha256", self.digest, ok=ok)

    def test_lookup_and_chronology(self):
        self.assertIn("3 passages from 2 sources", self.build())
        matches = self.cli("relay_mode")
        for value in ("3 matching passages", "docs/decision.md:1-1", "docs/decision.md:3-3",
                      "amber", "blue", "history/session.jsonl:1-1", "fixture-turn", "2026-01-02"):
            self.assertIn(value, matches)
        self.assertIn("--offset 1", self.cli("--page-size", "1", "relay_mode"))
        self.assertIn("0 matching passages", self.cli("outside_unique_marker"))
        self.assertEqual(self.index.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.index.parent.iterdir()), [self.index])

    def test_stale_and_atomic_rebuild(self):
        self.build()
        before = self.index.read_bytes()
        (self.root / self.paths[0]).write_text("different")
        self.assertIn("Stale source", self.cli("amber", ok=False))
        self.assertIn("Stale source", self.build(ok=False))
        self.assertEqual(before, self.index.read_bytes())

    def test_digest_symlink_and_invalid_path(self):
        doc = self.root / self.paths[0]
        doc.unlink()
        doc.symlink_to(self.secret)
        self.freeze()
        self.assertIn("Too many levels", self.build(ok=False))
        self.paths = ["../excluded"]
        self.freeze()
        self.assertIn("Invalid source path", self.build(ok=False))
        self.digest = "incorrect"
        self.assertIn("manifest digest mismatch", self.build(ok=False))

    def test_directory_link_and_ambiguous_session(self):
        docs = self.root / "docs"
        moved = self.root.parent / "other-project"
        docs.rename(moved)
        docs.symlink_to(moved, target_is_directory=True)
        self.build(ok=False)
        docs.unlink()
        moved.rename(docs)
        history = self.root / self.paths[1]
        item = json.loads(history.read_text())
        item["sessionId"] = "other-project-session"
        history.write_text(json.dumps(item))
        self.freeze()
        self.assertIn("Ambiguous", self.build(ok=False))


if __name__ == "__main__":
    unittest.main()
