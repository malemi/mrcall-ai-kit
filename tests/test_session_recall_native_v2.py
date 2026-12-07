"""Deterministic coverage for the protocol-2 (M1) parts of the native runner that need
no client: view assembly, manifest/digest verification, and result bookkeeping. The
client-driving paths (prepare_v2's installer run, run_claude_item_v2, run_codex_item_v2,
probe_v2) are proven separately through native Docker sessions; see docs/session-recall.md.
"""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tests/session_recall_native.py"
spec = importlib.util.spec_from_file_location("session_recall_native_under_test", SCRIPT)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ProtocolDetection(unittest.TestCase):
    def test_missing_manifest_is_protocol_one(self):
        with tempfile.TemporaryDirectory() as base:
            self.assertEqual(runner.protocol_of(Path(base)), 1)

    def test_manifest_without_protocol_key_is_protocol_one(self):
        with tempfile.TemporaryDirectory() as base:
            state = Path(base)
            (state / "key").mkdir()
            (state / "key/manifest.json").write_text(json.dumps({"project": "x"}))
            self.assertEqual(runner.protocol_of(state), 1)

    def test_protocol_two_is_detected(self):
        with tempfile.TemporaryDirectory() as base:
            state = Path(base)
            (state / "key").mkdir()
            (state / "key/manifest.json").write_text(json.dumps({"protocol": 2}))
            self.assertEqual(runner.protocol_of(state), 2)


class ProfileResolution(unittest.TestCase):
    def test_probe_reuses_baseline_profile(self):
        self.assertEqual(runner.profile_of("probe"), "baseline")

    def test_other_arms_pass_through(self):
        self.assertEqual(runner.profile_of("baseline"), "baseline")
        self.assertEqual(runner.profile_of("treatment"), "treatment")


class KeyIsolationGuard(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        (self.state / "key").mkdir()
        (self.state / "key/secret.txt").write_text("private")
        (self.state / "checkout").mkdir()

    def test_refuses_a_path_inside_key(self):
        with self.assertRaises(ValueError):
            runner.assert_outside_key(self.state, self.state / "key" / "secret.txt")
        with self.assertRaises(ValueError):
            runner.assert_outside_key(self.state, self.state / "key")

    def test_allows_a_path_outside_key(self):
        runner.assert_outside_key(self.state, self.state / "checkout")  # must not raise

    def test_mount2_enforces_the_same_guard(self):
        args = []
        with self.assertRaises(ValueError):
            runner.mount2(self.state, args, self.state / "key" / "secret.txt", "/opt/secret")

    def test_mount2_rejects_a_missing_source(self):
        args = []
        with self.assertRaises(FileNotFoundError):
            runner.mount2(self.state, args, self.state / "checkout" / "absent", "/workspace")

    def test_mount2_readonly_flag(self):
        args = []
        runner.mount2(self.state, args, self.state / "checkout", "/workspace", readonly=True)
        self.assertTrue(args[-1].endswith(",readonly"))
        args = []
        runner.mount2(self.state, args, self.state / "checkout", "/workspace", readonly=False)
        self.assertFalse(args[-1].endswith(",readonly"))


class EnvironmentAndCheckoutVerification(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        checkout = self.state / "checkout"
        checkout.mkdir()
        subprocess.run(["git", "init", "-q", str(checkout)], check=True)
        subprocess.run(["git", "-C", str(checkout), "config", "user.email", "fixture@localhost"], check=True)
        subprocess.run(["git", "-C", str(checkout), "config", "user.name", "Fixture"], check=True)
        (checkout / "README.md").write_text("fixture\n")
        subprocess.run(["git", "-C", str(checkout), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(checkout), "commit", "-q", "-m", "fixture"], check=True)
        self.revision = subprocess.check_output(["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
        binary = self.state / "bin"
        binary.write_text("#!/bin/sh\necho fixture\n")
        overlay = self.state / "runtime/home-overlay/baseline/claude"
        overlay.mkdir(parents=True)
        (overlay / "marker.txt").write_text("installed\n")
        self.environment = {
            "protocol": 2, "image": "fixture:latest", "revision": self.revision,
            "project_path": "/home/evaluator/work/kit", "home_path": "/home/evaluator",
            "prompt": runner.PROMPT,
            "clients": {"baseline": {"claude": {
                "binary": str(binary), "binary_sha256": sha(binary.read_bytes()),
                "version": "fixture", "model": "m", "effort": "medium", "install_args": [],
                "install_sha256": {"marker.txt": sha((overlay / "marker.txt").read_bytes())},
                "flags": runner.expected_flags_v2("m", "medium", "/home/evaluator", "claude"),
            }}},
        }

    def test_verify_environment_accepts_the_matching_fixture(self):
        runner.verify_environment_v2(self.state, self.environment)  # must not raise

    def test_verify_environment_rejects_wrong_protocol(self):
        bad = dict(self.environment, protocol=1)
        with self.assertRaises(ValueError):
            runner.verify_environment_v2(self.state, bad)

    def test_verify_environment_rejects_changed_prompt(self):
        bad = dict(self.environment, prompt="changed")
        with self.assertRaises(ValueError):
            runner.verify_environment_v2(self.state, bad)

    def test_verify_environment_rejects_changed_binary(self):
        binary = Path(self.environment["clients"]["baseline"]["claude"]["binary"])
        binary.write_text("#!/bin/sh\necho mutated\n")
        with self.assertRaises(ValueError):
            runner.verify_environment_v2(self.state, self.environment)

    def test_verify_environment_rejects_changed_installed_overlay(self):
        overlay = self.state / "runtime/home-overlay/baseline/claude/marker.txt"
        overlay.write_text("mutated\n")
        with self.assertRaises(ValueError):
            runner.verify_environment_v2(self.state, self.environment)

    def test_verify_environment_rejects_changed_flags(self):
        bad = json.loads(json.dumps(self.environment))
        bad["clients"]["baseline"]["claude"]["flags"]["task"].append("--extra-flag")
        with self.assertRaises(ValueError):
            runner.verify_environment_v2(self.state, bad)

    def test_verify_environment_rejects_a_model_changed_without_its_flags(self):
        bad = json.loads(json.dumps(self.environment))
        bad["clients"]["baseline"]["claude"]["model"] = "a-different-model"
        with self.assertRaises(ValueError):
            runner.verify_environment_v2(self.state, bad)

    def test_verify_checkout_accepts_the_clean_fixture(self):
        runner.verify_checkout_v2(self.state, self.environment)  # must not raise

    def test_verify_checkout_rejects_a_moved_revision(self):
        (self.state / "checkout" / "README.md").write_text("changed\n")
        subprocess.run(["git", "-C", str(self.state / "checkout"), "commit", "-aqm", "drift"], check=True)
        with self.assertRaises(ValueError):
            runner.verify_checkout_v2(self.state, self.environment)

    def test_verify_checkout_rejects_a_dirty_working_tree(self):
        (self.state / "checkout" / "README.md").write_text("dirty\n")
        with self.assertRaises(ValueError):
            runner.verify_checkout_v2(self.state, self.environment)


class HomeVerification(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        home = self.state / "home/.claude"
        home.mkdir(parents=True)
        (home / "history.jsonl").write_text('{"ok": true}\n')
        data = (home / "history.jsonl").read_bytes()
        key = self.state / "key"
        key.mkdir()
        (key / "manifest.json").write_text(json.dumps({
            "protocol": 2, "files": [{"path": ".claude/history.jsonl", "sha256": sha(data), "bytes": len(data)}],
        }))

    def test_accepts_the_matching_fixture(self):
        runner.verify_home_v2(self.state)  # must not raise

    def test_rejects_changed_content(self):
        (self.state / "home/.claude/history.jsonl").write_text('{"ok": false}\n')
        with self.assertRaises(ValueError):
            runner.verify_home_v2(self.state)

    def test_rejects_a_missing_file(self):
        (self.state / "home/.claude/history.jsonl").unlink()
        with self.assertRaises(ValueError):
            runner.verify_home_v2(self.state)

    def test_rejects_path_traversal_in_the_manifest(self):
        manifest = json.loads((self.state / "key/manifest.json").read_text())
        manifest["files"][0]["path"] = "../../../etc/passwd"
        (self.state / "key/manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(ValueError):
            runner.verify_home_v2(self.state)

    def test_rejects_an_absolute_path_in_the_manifest(self):
        manifest = json.loads((self.state / "key/manifest.json").read_text())
        manifest["files"][0]["path"] = "/etc/passwd"
        (self.state / "key/manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(ValueError):
            runner.verify_home_v2(self.state)


class KeySeal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        key = self.state / "key"
        key.mkdir()
        (key / "questions.json").write_text("[]\n")
        seal = subprocess.check_output(["sha256sum", "questions.json"], cwd=key, text=True)
        (key / "freeze.sha256").write_text(seal)
        self.environment = {"freeze_sha256": sha((key / "freeze.sha256").read_bytes())}

    def test_accepts_the_sealed_key(self):
        runner.verify_key_v2(self.state, self.environment)  # must not raise

    def test_rejects_a_key_file_changed_after_the_seal(self):
        (self.state / "key/questions.json").write_text("[1]\n")
        with self.assertRaises(subprocess.CalledProcessError):
            runner.verify_key_v2(self.state, self.environment)

    def test_rejects_a_key_resealed_after_preparation(self):
        key = self.state / "key"
        (key / "questions.json").write_text("[1]\n")
        (key / "freeze.sha256").write_text(subprocess.check_output(["sha256sum", "questions.json"], cwd=key, text=True))
        with self.assertRaises(ValueError):
            runner.verify_key_v2(self.state, self.environment)


class ViewMustNotHold(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def check(self, *patterns):
        runner.assert_view_omits(self.home, runner.forbidden_view_paths({"view_must_not_hold": list(patterns)}))

    def test_a_manifest_without_the_field_forbids_nothing(self):
        self.assertEqual(runner.forbidden_view_paths({"protocol": 2}), [])

    def test_accepts_a_view_without_the_forbidden_path(self):
        self.check(".client/usage.json")  # must not raise

    def test_rejects_a_view_that_holds_the_forbidden_path(self):
        (self.home / ".client").mkdir()
        (self.home / ".client/usage.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.check(".client/usage.json")

    def test_a_pattern_matches_hidden_and_wildcard_names(self):
        (self.home / ".client/projects/-some-project/memory").mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.check(".client/projects/*/memory")
        (self.home / ".other").mkdir()
        (self.home / ".other/state_5.sqlite-wal").write_text("")
        with self.assertRaises(ValueError):
            self.check(".other/state_*.sqlite*")

    def test_rejects_a_dangling_symlink_at_the_forbidden_path(self):
        (self.home / "usage.json").symlink_to(self.home / "absent")
        with self.assertRaises(ValueError):
            self.check("usage.json")

    def test_the_store_root_is_exempt_beneath_a_forbidden_directory(self):
        store = self.home / runner.STORE_RELATIVE
        store.mkdir(parents=True)
        (store / "project.sqlite").write_text("")
        self.check(runner.STORE_RELATIVE.parent.as_posix())  # must not raise

    def test_anything_else_beneath_that_directory_is_refused(self):
        store = self.home / runner.STORE_RELATIVE
        store.mkdir(parents=True)
        (store.parent / "reviews").mkdir()
        with self.assertRaises(ValueError):
            self.check(runner.STORE_RELATIVE.parent.as_posix())

    def test_rejects_path_traversal_and_absolute_paths(self):
        for name in ("../outside", "/etc/passwd"):
            with self.assertRaises(ValueError):
                runner.forbidden_view_paths({"view_must_not_hold": [name]})


class AttemptHomeAssembly(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        overlay = self.state / "runtime/home-overlay/baseline/claude"
        overlay.mkdir(parents=True)
        (overlay / ".claude/commands").mkdir(parents=True)
        (overlay / ".claude/commands/doc-start.md").write_text("installed command\n")
        frozen = self.state / "home/.claude/projects/-home-evaluator-work-kit"
        frozen.mkdir(parents=True)
        (frozen / "old-session.jsonl").write_text('{"type": "user"}\n')
        self.environment = {"home_path": "/home/evaluator", "project_path": "/home/evaluator/work/kit"}

    def test_merges_installed_overlay_and_frozen_history(self):
        with tempfile.TemporaryDirectory() as scratch:
            home = runner.build_attempt_home(self.state, self.environment, "baseline", "claude", Path(scratch))
            self.assertEqual((home / ".claude/commands/doc-start.md").read_text(), "installed command\n")
            self.assertTrue((home / ".claude/projects/-home-evaluator-work-kit/old-session.jsonl").is_file())

    def test_precreates_a_nested_project_mountpoint_as_its_own_owner(self):
        with tempfile.TemporaryDirectory() as scratch:
            home = runner.build_attempt_home(self.state, self.environment, "baseline", "claude", Path(scratch))
            mountpoint = home / "work/kit"
            self.assertTrue(mountpoint.is_dir())
            self.assertEqual(mountpoint.stat().st_uid, os.getuid())

    def test_leaves_a_disjoint_project_path_untouched(self):
        environment = dict(self.environment, project_path="/elsewhere/kit")
        with tempfile.TemporaryDirectory() as scratch:
            home = runner.build_attempt_home(self.state, environment, "baseline", "claude", Path(scratch))
            self.assertFalse((home / "elsewhere").exists())

    def test_probe_profile_reuses_the_baseline_overlay(self):
        with tempfile.TemporaryDirectory() as scratch:
            home = runner.build_attempt_home(self.state, self.environment, "probe", "claude", Path(scratch))
            self.assertTrue((home / ".claude/commands/doc-start.md").is_file())


class OwnerPermissionPreservation(unittest.TestCase):
    def test_add_owner_rwx_preserves_an_existing_executable_bit(self):
        with tempfile.TemporaryDirectory() as scratch:
            script = Path(scratch) / "run.sh"
            script.write_text("#!/bin/sh\n")
            os.chmod(script, 0o555)
            runner.add_owner_rwx(str(script), directory=False)
            mode = script.stat().st_mode
            self.assertTrue(mode & stat.S_IWUSR)
            self.assertTrue(mode & stat.S_IXUSR, "executable bit must survive the write-permission fix")

    def test_add_owner_rwx_does_not_invent_an_executable_bit(self):
        with tempfile.TemporaryDirectory() as scratch:
            doc = Path(scratch) / "doc.md"
            doc.write_text("text\n")
            os.chmod(doc, 0o444)
            runner.add_owner_rwx(str(doc), directory=False)
            mode = doc.stat().st_mode
            self.assertTrue(mode & stat.S_IWUSR)
            self.assertFalse(mode & stat.S_IXUSR)


class MechanicalGateExtraction(unittest.TestCase):
    def test_finds_the_marker_nested_inside_mixed_event_shapes(self):
        gate = {"harness_version": 9, "mechanical_gate": "clean", "indexed_docs": 10}
        events = [
            {"type": "thread.started", "thread_id": "x"},
            {"type": "item.completed", "item": {"type": "mcp_tool_call", "result": {"content": [
                {"type": "text", "text": "noise\n" + json.dumps(gate) + "\nmore noise"},
            ]}}},
        ]
        found = runner.find_gate(events)
        self.assertEqual(found, gate)

    def test_ignores_json_without_the_harness_markers(self):
        events = [{"type": "x", "text": json.dumps({"harness_version": 9})},
                  {"type": "y", "text": json.dumps({"mechanical_gate": "clean"})}]
        self.assertIsNone(runner.find_gate(events))

    def test_keeps_the_last_occurrence(self):
        first = {"harness_version": 9, "mechanical_gate": "violations"}
        second = {"harness_version": 9, "mechanical_gate": "clean"}
        events = [{"text": json.dumps(first)}, {"text": json.dumps(second)}]
        self.assertEqual(runner.find_gate(events), second)


class FlagAssembly(unittest.TestCase):
    def setUp(self):
        self.environment = {"clients": {"baseline": {
            "claude": {"model": "claude-opus-5-5", "effort": "medium"},
            "codex": {"model": "gpt-6.2-astra", "effort": "medium"},
        }}}

    def test_claude_question_mode_excludes_edit_write(self):
        flags = runner.claude_flags_v2(self.environment, "baseline", "claude", "/home/evaluator", "question")
        tools_index = flags.index("--tools") + 1
        self.assertNotIn("Edit", flags[tools_index])
        self.assertNotIn("Write", flags)

    def test_claude_task_mode_adds_edit_write(self):
        flags = runner.claude_flags_v2(self.environment, "baseline", "claude", "/home/evaluator", "task")
        tools_index = flags.index("--tools") + 1
        self.assertIn("Edit", flags[tools_index])
        self.assertIn("Write", flags)

    def test_claude_disallows_reading_the_login_file(self):
        flags = runner.claude_flags_v2(self.environment, "baseline", "claude", "/home/evaluator", "question")
        self.assertIn("Read(//home/evaluator/.claude/.credentials.json)", flags)

    def test_codex_flags_carry_the_pinned_model_and_effort(self):
        flags = runner.codex_flags_v2(self.environment, "baseline", "codex")
        self.assertIn("--model", flags)
        self.assertEqual(flags[flags.index("--model") + 1], "gpt-6.2-astra")
        self.assertIn("model_reasoning_effort=medium", flags)

    def test_codex_disables_its_native_shell_tool(self):
        flags = runner.codex_flags_v2(self.environment, "baseline", "codex")
        self.assertIn("shell_tool", flags)
        self.assertIn("multi_agent", flags)

    def test_probe_arm_resolves_through_the_baseline_profile(self):
        flags = runner.codex_flags_v2(self.environment, "probe", "codex")
        self.assertEqual(flags[flags.index("--model") + 1], "gpt-6.2-astra")


class DiffCapture(unittest.TestCase):
    def test_captures_tracked_and_untracked_changes(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "fixture@localhost"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Fixture"], check=True)
            (root / "existing.txt").write_text("before\n")
            subprocess.run(["git", "-C", str(root), "add", "existing.txt"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "fixture"], check=True)
            (root / "existing.txt").write_text("after\n")
            (root / "new.txt").write_text("brand new\n")
            diff = runner.capture_diff(root)
            self.assertIn("-before", diff)
            self.assertIn("+after", diff)
            self.assertIn("new.txt", diff)
            self.assertIn("+brand new", diff)


class ItemIdValidation(unittest.TestCase):
    def test_rejects_a_path_traversal_id(self):
        with tempfile.TemporaryDirectory() as scratch:
            with self.assertRaises(ValueError):
                runner.run_item_v2(Path(scratch), {}, "baseline", "claude", "question",
                                   {"id": "../escape", "question": "x"})

    def test_rejects_a_slash_in_the_id(self):
        with tempfile.TemporaryDirectory() as scratch:
            with self.assertRaises(ValueError):
                runner.run_item_v2(Path(scratch), {}, "baseline", "claude", "question",
                                   {"id": "a/b", "question": "x"})


class ResultBookkeeping(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.questions = [{"id": "q1", "question": "x"}, {"id": "q2", "question": "y"}]
        self.tasks = [{"id": "t1", "prompt": "z"}]

    def write_result(self, client, ident, session_id):
        directory = self.state / "runs/baseline" / client / ident
        directory.mkdir(parents=True)
        (directory / "result.json").write_text(json.dumps({"session_id": session_id}))

    def test_passes_with_the_expected_distinct_count(self):
        for client in ("claude", "codex"):
            for ident in ("q1", "q2", "t1"):
                self.write_result(client, ident, f"{client}-{ident}")
        out = io.StringIO()
        with redirect_stdout(out):
            runner.summarize_baseline_v2(self.state, ["claude", "codex"], self.questions, self.tasks)
        summary = json.loads(out.getvalue())
        self.assertEqual(summary["distinct_sessions"], 6)
        self.assertEqual(summary["per_client"], 3)

    def test_rejects_a_duplicate_session_id_across_items(self):
        for ident in ("q1", "q2", "t1"):
            self.write_result("claude", ident, "same-id-everywhere")
        with self.assertRaises(ValueError):
            runner.summarize_baseline_v2(self.state, ["claude"], self.questions, self.tasks)

    def test_rejects_a_missing_result(self):
        self.write_result("claude", "q1", "claude-q1")
        self.write_result("claude", "t1", "claude-t1")
        # q2 never ran.
        with self.assertRaises(FileNotFoundError):
            runner.summarize_baseline_v2(self.state, ["claude"], self.questions, self.tasks)


class MaskClassification(unittest.TestCase):
    def setUp(self):
        self.project_path = Path("/home/evaluator/work/kit")
        self.home_path = Path("/home/evaluator")

    def test_a_path_under_project_classifies_as_project(self):
        classification, relative = runner.classify_mask_v2(
            self.project_path / "docs/sessions/x.md", self.project_path, self.home_path)
        self.assertEqual((classification, str(relative)), ("project", "docs/sessions/x.md"))

    def test_a_path_under_home_but_not_project_classifies_as_home(self):
        classification, relative = runner.classify_mask_v2(
            self.home_path / ".cache/thing", self.project_path, self.home_path)
        self.assertEqual((classification, str(relative)), ("home", ".cache/thing"))

    def test_an_unrelated_path_classifies_as_external(self):
        classification, relative = runner.classify_mask_v2(
            Path("/var/evidence/logs.tar.gz"), self.project_path, self.home_path)
        self.assertEqual((classification, relative), ("external", None))

    def test_project_wins_when_nested_under_home(self):
        # project_path is itself under home_path in the realistic layout; a path
        # under both must resolve to the more specific "project", not "home".
        classification, relative = runner.classify_mask_v2(
            self.project_path / "a.md", self.home_path, self.home_path.parent)
        self.assertNotEqual(classification, "home")


class MetadataMasks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        (self.state / "runtime").mkdir(parents=True)
        self.key_manifest = {"project_path": "/home/evaluator/work/kit", "home_path": "/home/evaluator"}

    def test_an_external_path_must_exist_on_this_host(self):
        with self.assertRaises(FileNotFoundError):
            runner.metadata_masks_v2(self.state, self.key_manifest, [Path("/no/such/file")])

    def test_an_external_mask_is_a_zero_byte_unreadable_file(self):
        real = self.state / "evidence.txt"
        real.write_text("real content\n")
        masks = runner.metadata_masks_v2(self.state, self.key_manifest, [real])
        self.assertEqual(len(masks), 1)
        self.assertEqual(masks[0]["classification"], "external")
        asset = self.state / "runtime/metadata" / masks[0]["mask"]
        self.assertEqual(asset.stat().st_size, 0)
        self.assertEqual(asset.stat().st_mode & 0o777, 0)

    def test_a_project_path_mask_needs_no_real_file_on_this_host(self):
        # The whole point: the real file is untracked and invisible to a clone —
        # there is nothing on this machine, or any machine but the maintainer's, to
        # check existence against.
        fictional = Path("/home/evaluator/work/kit/docs/sessions/missing.md")
        masks = runner.metadata_masks_v2(self.state, self.key_manifest, [fictional])
        self.assertEqual(masks[0]["classification"], "project")
        self.assertEqual(masks[0]["relative"], "docs/sessions/missing.md")

    def test_mask_absolute_path_reconstructs_each_classification(self):
        environment = {"project_path": "/home/evaluator/work/kit", "home_path": "/home/evaluator"}
        project_mask = {"classification": "project", "relative": "docs/sessions/x.md"}
        home_mask = {"classification": "home", "relative": ".cache/y"}
        external_mask = {"classification": "external", "path": "/var/evidence/z"}
        self.assertEqual(runner.mask_absolute_path(project_mask, environment),
                         "/home/evaluator/work/kit/docs/sessions/x.md")
        self.assertEqual(runner.mask_absolute_path(home_mask, environment), "/home/evaluator/.cache/y")
        self.assertEqual(runner.mask_absolute_path(external_mask, environment), "/var/evidence/z")


class MaskStubSelection(unittest.TestCase):
    def test_outside_docs_needs_nothing_and_stays_unreadable(self):
        content, readable = runner.mask_stub_for(Path("elsewhere/x.txt"))
        self.assertEqual(content, b"")
        self.assertFalse(readable)

    def test_a_docs_markdown_file_needs_only_to_be_openable(self):
        # doc-check.py's index_docs() rglobs every docs/**/*.md as a source document
        # to scan for its own outgoing links, confirmed by running it against a
        # mode-000 stand-in there: it crashes with PermissionError rather than
        # treating the file as an unreadable dead-link target.
        content, readable = runner.mask_stub_for(Path("docs/evidence.md"))
        self.assertEqual(content, b"")
        self.assertTrue(readable)

    def test_a_non_markdown_file_under_docs_needs_neither(self):
        content, readable = runner.mask_stub_for(Path("docs/evidence.tar.gz"))
        self.assertEqual(content, b"")
        self.assertFalse(readable)

    def test_a_session_file_needs_minimal_closed_frontmatter(self):
        # check_session_statuses further validates docs/sessions/*.md for YAML
        # frontmatter with a `status`, confirmed the same way: it reports "missing
        # YAML frontmatter with `status`" against an empty stand-in there.
        content, readable = runner.mask_stub_for(Path("docs/sessions/x.md"))
        self.assertEqual(content, runner.SESSION_FILE_STUB)
        self.assertIn(b"status: closed", content)
        self.assertTrue(readable)


class MaskWriting(unittest.TestCase):
    def test_writes_the_selected_stub_and_permission(self):
        with tempfile.TemporaryDirectory() as root:
            runner.write_mask_into(Path(root), Path("docs/sessions/x.md"))
            target = Path(root) / "docs/sessions/x.md"
            self.assertEqual(target.read_bytes(), runner.SESSION_FILE_STUB)
            self.assertEqual(target.stat().st_mode & 0o777, 0o400)

    def test_writes_zero_bytes_and_mode_000_when_unneeded(self):
        with tempfile.TemporaryDirectory() as root:
            runner.write_mask_into(Path(root), Path("elsewhere/x.txt"))
            target = Path(root) / "elsewhere/x.txt"
            self.assertEqual(target.stat().st_size, 0)
            self.assertEqual(target.stat().st_mode & 0o777, 0)

    def test_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                runner.write_mask_into(Path(root), Path("../escape.md"))

    def test_rejects_an_absolute_relative_path(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                runner.write_mask_into(Path(root), Path("/etc/passwd"))


class DiffExcludesMasks(unittest.TestCase):
    def test_a_masked_path_never_appears_in_the_captured_diff(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "fixture@localhost"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Fixture"], check=True)
            (root / "existing.txt").write_text("before\n")
            subprocess.run(["git", "-C", str(root), "add", "existing.txt"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "fixture"], check=True)
            (root / "task-output.txt").write_text("the task's own change\n")
            runner.write_mask_into(root, Path("docs/sessions/x.md"))
            diff = runner.capture_diff(root, exclude=[Path("docs/sessions/x.md")])
            self.assertIn("task-output.txt", diff)
            self.assertNotIn("sessions", diff)

    def test_also_excludes_a_mask_already_covered_by_gitignore(self):
        # An explicit exclude pathspec for a path git already ignores makes `git add`
        # refuse outright ("ignored by one of your .gitignore files") instead of just
        # excluding it — this is the realistic case, since the real file a mask
        # stands in for is untracked for exactly that reason.
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "fixture@localhost"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Fixture"], check=True)
            (root / ".gitignore").write_text("docs/sessions/\n")
            (root / "existing.txt").write_text("before\n")
            subprocess.run(["git", "-C", str(root), "add", "existing.txt", ".gitignore"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "fixture"], check=True)
            (root / "task-output.txt").write_text("the task's own change\n")
            runner.write_mask_into(root, Path("docs/sessions/x.md"))
            diff = runner.capture_diff(root, exclude=[Path("docs/sessions/x.md")])
            self.assertIn("task-output.txt", diff)
            self.assertNotIn("sessions", diff)


class StoreDirectory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.environment = {"home_path": "/home/evaluator", "project_path": "/home/evaluator/work/kit"}

    def test_the_store_subpath_is_excluded_from_the_home_merge(self):
        overlay = self.state / "runtime/home-overlay/baseline/claude"
        staged = overlay / runner.STORE_RELATIVE
        staged.mkdir(parents=True)
        (staged / "seed.json").write_text("{}")
        (self.state / "home").mkdir()
        with tempfile.TemporaryDirectory() as scratch:
            home = runner.build_attempt_home(self.state, self.environment, "baseline", "claude", Path(scratch))
            # It exists as an empty, self-owned mountpoint, not a copy of the staged seed —
            # the live store is mounted there separately, by build_store_v2 below.
            mountpoint = home / runner.STORE_RELATIVE
            self.assertTrue(mountpoint.is_dir())
            self.assertEqual(list(mountpoint.iterdir()), [])
            self.assertEqual(mountpoint.stat().st_uid, os.getuid())

    def test_build_store_initialises_from_the_arms_staged_home(self):
        overlay = self.state / "runtime/home-overlay/baseline/claude"
        staged = overlay / runner.STORE_RELATIVE
        staged.mkdir(parents=True)
        (staged / "seed.json").write_text("{}")
        with tempfile.TemporaryDirectory() as scratch:
            store = runner.build_store_v2(self.state, self.environment, "baseline", "claude", Path(scratch))
            self.assertEqual((store / "seed.json").read_text(), "{}")

    def test_build_store_is_empty_when_the_arm_stages_nothing_there(self):
        (self.state / "runtime/home-overlay/baseline/claude").mkdir(parents=True)
        with tempfile.TemporaryDirectory() as scratch:
            store = runner.build_store_v2(self.state, self.environment, "baseline", "claude", Path(scratch))
            self.assertEqual(list(store.iterdir()), [])


class CodexLoginFreshness(unittest.TestCase):
    def test_claude_is_never_checked(self):
        runner.check_codex_login_fresh("claude")  # must not raise, must not touch any file

    def test_accepts_a_recent_refresh(self):
        with tempfile.TemporaryDirectory() as home:
            auth = Path(home) / "auth.json"
            now = datetime.now(timezone.utc).isoformat()
            auth.write_text(json.dumps({"last_refresh": now, "tokens": {"access_token": "x"}}))
            with mock.patch.dict(os.environ, {"CODEX_HOME": home}):
                runner.check_codex_login_fresh("codex")  # must not raise

    def test_rejects_a_stale_refresh(self):
        with tempfile.TemporaryDirectory() as home:
            auth = Path(home) / "auth.json"
            stale = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
            auth.write_text(json.dumps({"last_refresh": stale, "tokens": {"access_token": "x"}}))
            with mock.patch.dict(os.environ, {"CODEX_HOME": home}):
                with self.assertRaises(ValueError):
                    runner.check_codex_login_fresh("codex")

    def test_rejects_a_missing_timestamp(self):
        with tempfile.TemporaryDirectory() as home:
            auth = Path(home) / "auth.json"
            auth.write_text(json.dumps({"tokens": {"access_token": "x"}}))
            with mock.patch.dict(os.environ, {"CODEX_HOME": home}):
                with self.assertRaises(ValueError):
                    runner.check_codex_login_fresh("codex")

    def test_never_logs_the_tokens_on_rejection(self):
        with tempfile.TemporaryDirectory() as home:
            auth = Path(home) / "auth.json"
            stale = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
            auth.write_text(json.dumps({"last_refresh": stale, "tokens": {"access_token": "super-secret-token"}}))
            with mock.patch.dict(os.environ, {"CODEX_HOME": home}):
                try:
                    runner.check_codex_login_fresh("codex")
                except ValueError as error:
                    self.assertNotIn("super-secret-token", str(error))


class ExpectedFlagsShape(unittest.TestCase):
    def test_claude_flags_are_recorded_for_both_modes(self):
        flags = runner.expected_flags_v2("claude-opus-5-5", "medium", "/home/evaluator", "claude")
        self.assertEqual(set(flags), {"question", "task"})
        self.assertNotIn("Edit", flags["question"][flags["question"].index("--tools") + 1])
        self.assertIn("Edit", flags["task"][flags["task"].index("--tools") + 1])

    def test_codex_flags_are_recorded_for_both_modes_even_though_identical(self):
        flags = runner.expected_flags_v2("gpt-6.2-astra", "medium", "/home/evaluator", "codex")
        self.assertEqual(set(flags), {"question", "task"})
        self.assertEqual(flags["question"], flags["task"])


if __name__ == "__main__":
    unittest.main()
