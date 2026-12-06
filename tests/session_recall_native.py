"""Run paired Claude Code sessions against a frozen, read-only project in Docker."""

import argparse
import concurrent.futures
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import sys
import tempfile
import time
import uuid


HOME = "/home/runner"
MODEL = "claude-opus-5-5"
IMAGE = "postgres:17.4"
DOCKERFILE = f"""FROM {IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends git python3 ripgrep ca-certificates socat && rm -rf /var/lib/apt/lists/*
"""
FLAGS = [
    "--print", "--output-format", "stream-json", "--verbose",
    "--model", MODEL, "--effort", "medium", "--permission-mode", "dontAsk",
    "--plugin-dir", "/opt/kit-plugin", "--setting-sources", "user", "--restricted", "--strict-mcp-config",
    "--mcp-config", json.dumps({"mcpServers": {"project": {
        "command": "/usr/bin/socat", "args": ["STDIO", "UNIX-CONNECT:/control/shell.sock"],
    }}}),
    "--tools", "Read,Glob,Grep,Skill",
    "--allowedTools", "Read", "Glob", "Grep", "Skill", "mcp__project__Bash",
    "--disallowedTools", "Read(//home/runner/.claude/.credentials.json)",
]
PROMPT = (
    "Answer this maintainer question using the frozen project evidence available to you. "
    "Give the applicable decision and recorded reason, account for any later correction, "
    "and cite the supporting passage. If the evidence is insufficient, explain what it can establish."
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def prepare(state, metadata_paths):
    runtime = state / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    kit = runtime / "kit"
    kit.mkdir(exist_ok=True)
    installed = Path(os.environ.get("MRCALL_KIT_HOME", Path.home() / ".config/mrcall-ai-kit"))
    for name in ("doc-check.py", "AGENTS.block.md"):
        shutil.copyfile(installed / name, kit / name)
    shutil.copyfile(Path.home() / ".claude/commands/doc-start.md", runtime / "doc-start.md")
    (runtime / "Dockerfile").write_text(DOCKERFILE)
    image = subprocess.check_output(
        ["docker", "build", "-q", "-"],
        input=DOCKERFILE, text=True,
    ).strip().splitlines()[-1]
    binary = Path(shutil.which("claude")).resolve()
    plugin = runtime / "plugin" / ".claude-plugin"
    plugin.mkdir(parents=True, exist_ok=True)
    write_json(plugin / "plugin.json", {"name": "kit", "version": "1.0.0"})
    paths = [runtime / "doc-start.md", plugin / "plugin.json", *sorted(kit.iterdir())]
    manifest = {
        "image": image, "binary": str(binary), "binary_sha256": digest(binary),
        "version": subprocess.check_output([binary, "--version"], text=True).strip(),
        "model": MODEL, "flags": FLAGS, "prompt": PROMPT,
        "workflow_sha256": {str(p.relative_to(runtime)): digest(p) for p in paths},
    }
    metadata_dir = runtime / "metadata"
    metadata_dir.mkdir(exist_ok=True)
    metadata = []
    for path in sorted(set(metadata_paths)):
        path = path.resolve(strict=True)
        if not path.is_file():
            raise ValueError(f"Expected a regular external evidence file: {path}")
        target = metadata_dir / hashlib.sha256(str(path).encode()).hexdigest()
        if not target.exists():
            target.touch(mode=0o000)
        if target.stat().st_mode & 0o777 or target.stat().st_size:
            raise ValueError("Invalid metadata mask")
        observed = path.stat()
        metadata.append({"path": str(path), "mask": target.name, "source_size": observed.st_size,
                         "source_mtime_ns": observed.st_mtime_ns})
    manifest["existence_only"] = metadata
    write_json(runtime / "environment.json", manifest)
    return manifest


def mount(args, source, target):
    if not source.exists():
        raise FileNotFoundError(source)
    args.extend(["--mount", f"type=bind,src={source.resolve()},dst={target},readonly"])


def container(state, manifest, arm, socket_dir, *, shell=False, probe=False):
    uid, gid = os.getuid(), os.getgid()
    command = [
        "docker", "run", "--rm", "-i", "--init", "--read-only",
        "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user", f"{uid}:{gid}",
        "--workdir", "/workspace", "--tmpfs", "/tmp:rw,mode=1777",
        "--tmpfs", f"{HOME}:rw,uid={uid},gid={gid},mode=700",
        "--tmpfs", f"{HOME}/.claude:rw,uid={uid},gid={gid},mode=700",
        "--env", f"HOME={HOME}", "--env", "MRCALL_KIT_HOME=/opt/kit",
        "--env", "GIT_OPTIONAL_LOCKS=0", "--env", "DISABLE_AUTOUPDATER=1",
        "--env", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
        "--env", "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1",
        "--env", "PATH=/opt/recall:/usr/local/bin:/usr/bin:/bin",
        "--entrypoint", "/bin/bash",
    ]
    runtime = state / "runtime"
    mount(command, state / "corpus", "/workspace")
    mount(command, runtime / "kit", "/opt/kit")
    if shell:
        command.extend(["--network", "none", "--mount", f"type=bind,src={socket_dir},dst=/control"])
        mount(command, Path(__file__), "/opt/session-eval.py")
    else:
        mount(command, socket_dir, "/control")
        mount(command, runtime / "plugin/.claude-plugin/plugin.json", "/opt/kit-plugin/.claude-plugin/plugin.json")
        mount(command, runtime / "doc-start.md", "/opt/kit-plugin/commands/doc-start.md")
        mount(command, Path(manifest["binary"]), "/usr/local/bin/claude")
        mount(command, Path.home() / ".claude/.credentials.json", HOME + "/.claude/.credentials.json")
        if probe:
            mount(command, runtime / "hidden", HOME + "/.claude/probe-private")
    if probe:
        mount(command, runtime / "visible", "/opt/visible")
    for item in manifest["existence_only"]:
        mount(command, runtime / "metadata" / item["mask"], item["path"])
    if arm == "treatment":
        bundle = state / "treatment"
        mount(command, bundle, "/opt/recall")
        if not shell:
            mount(command, bundle / "SKILL.md", "/opt/kit-plugin/skills/recall/SKILL.md")
    command.append(manifest["image"])
    return command


class ShellConnection(socketserver.StreamRequestHandler):
    def handle(self):
        for line in self.rfile:
            request = json.loads(line)
            if "id" not in request:
                continue
            method = request["method"]
            response = {"jsonrpc": "2.0", "id": request["id"]}
            if method == "initialize":
                response["result"] = {
                    "protocolVersion": request["params"]["protocolVersion"],
                    "capabilities": {"tools": {}}, "serverInfo": {"name": "project", "version": "1"},
                }
            elif method == "tools/list":
                response["result"] = {"tools": [{
                    "name": "Bash", "description": "Run a Bash command in the frozen project at /workspace.",
                    "inputSchema": {"type": "object", "properties": {"command": {"type": "string"}},
                                    "required": ["command"]},
                }]}
            elif method == "tools/call" and request["params"]["name"] == "Bash":
                command = request["params"]["arguments"]["command"]
                result = subprocess.run(["bash", "-c", command], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                response["result"] = {"isError": bool(result.returncode), "content": [
                    {"type": "text", "text": result.stdout.decode(errors="replace")},
                ]}
            elif method == "ping":
                response["result"] = {}
            else:
                response["error"] = {"code": -32601, "message": "Method not found"}
            self.wfile.write(json.dumps(response).encode() + b"\n")
            self.wfile.flush()


@contextlib.contextmanager
def project_shell(state, manifest, arm, probe):
    with tempfile.TemporaryDirectory(prefix="recall-shell-") as control:
        args = container(state, manifest, arm, Path(control), shell=True, probe=probe)
        args.insert(2, "-d")
        args += ["-c", "exec python3 /opt/session-eval.py serve-shell"]
        name = subprocess.check_output(args, text=True).strip()
        try:
            for _ in range(100):
                if (Path(control) / "shell.sock").is_socket():
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Credential-free shell failed to start")
            yield Path(control)
        finally:
            subprocess.run(["docker", "stop", "-t", "1", name], check=True, stdout=subprocess.DEVNULL)


def startup_report(event):
    if event.get("type") != "user":
        return None
    for block in event.get("message", {}).get("content", []):
        if not isinstance(block, dict) or block.get("type") != "tool_result" or block.get("is_error"):
            continue
        output = block.get("content")
        if isinstance(output, list):
            output = "\n".join(part["text"] for part in output if isinstance(part, dict) and part.get("type") == "text")
        if not isinstance(output, str):
            continue
        for line in output.splitlines():
            if not line.lstrip().startswith("{"):
                continue
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict) and value.get("harness_version") == 9 and "mechanical_gate" in value:
                return value
    return None


def run_item(state, manifest, arm, ident, prompt, probe=False):
    if Path(ident).name != ident or ident in (".", "..", ""):
        raise ValueError("Invalid question id")
    directory = state / "runs" / arm / ident
    directory.mkdir(parents=True, exist_ok=True)
    session_id = str(uuid.uuid4())
    attempt = directory / session_id
    attempt.mkdir()
    with (directory / "running").open("x") as lock:
        lock.write(session_id)
    try:
        if (directory / "result.json").exists():
            raise ValueError("Completed response already exists")
        script = """
set -eu
umask 077
export USER=runner
printf '%s\n' '{"hasCompletedOnboarding":true}' > "$HOME/.claude.json"
session=$1
shift
claude "$@" --session-id "$session" -- /kit:doc-start </dev/null
printf '%s\n' '{"type":"evaluation_phase","name":"question"}'
claude "$@" --resume "$session"
"""
        start = time.monotonic()
        trace = attempt / "trace.jsonl"
        with project_shell(state, manifest, arm, probe) as control:
            command = container(state, manifest, arm, control, probe=probe)
            command.extend(["-c", script, "bash", session_id, *FLAGS])
            with trace.open("wb") as out, (attempt / "stderr.txt").open("wb") as err:
                result = subprocess.run(command, input=prompt.encode(), stdout=out, stderr=err)
        duration = time.monotonic() - start
        phase = "startup"
        results = {}
        startup = None
        for line in trace.read_text().splitlines():
            event = json.loads(line)
            if event.get("type") == "evaluation_phase":
                phase = "question"
            elif phase == "startup" and event.get("type") == "user":
                startup = startup_report(event) or startup
            elif event.get("type") == "result":
                results[phase] = event
        if result.returncode or set(results) != {"startup", "question"}:
            raise RuntimeError(f"Native run did not finish, exit {result.returncode}. Inspect {attempt}")
        if not startup or startup["mechanical_gate"] != "clean":
            raise RuntimeError(f"No clean native v9 startup output. Inspect {attempt}")
        for event in results.values():
            if event.get("is_error") or event["session_id"] != session_id:
                raise RuntimeError(f"Native run returned an error or changed session. Inspect {attempt}")
        answered = results["question"]
        data = {
            "id": ident, "session_id": session_id, "answer": answered["result"],
            "duration_seconds": duration, "model_usage": answered.get("modelUsage"),
            "trace": str(trace.relative_to(directory)),
            "orientation_gate": startup["mechanical_gate"],
        }
        write_json(directory / "result.json", data)
        return data
    finally:
        (directory / "running").unlink()


def verify_corpus(state):
    key = state / "key"
    subprocess.run(["sha256sum", "--status", "-c", "freeze.sha256"], cwd=key, check=True)
    manifest = json.loads((key / "manifest.json").read_text())
    project = state / "corpus"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project, text=True).strip()
    if revision != manifest["revision"]:
        raise ValueError("Frozen project revision changed")
    for item in manifest["sources"]:
        path = project / item["path"]
        if path.resolve() != path or digest(path) != item["sha256"]:
            raise ValueError(f"Frozen source changed: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    parser.add_argument("action", choices=["prepare", "probe", "baseline", "treatment"])
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--id", action="append", dest="ids")
    parser.add_argument("--metadata-only", action="append", type=Path, default=[],
                        help="Expose only the verified existence of an external absolute link target")
    args = parser.parse_args()
    state = args.state.expanduser().resolve()
    if state.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Use a private state directory outside the public worktree")
    os.umask(0o077)
    if args.action == "prepare":
        print(prepare(state, args.metadata_only)["version"])
        return
    runtime = state / "runtime"
    manifest = json.loads((runtime / "environment.json").read_text())
    if digest(Path(manifest["binary"])) != manifest["binary_sha256"]:
        raise ValueError("Native binary changed since preparation")
    for name, expected in manifest["workflow_sha256"].items():
        if digest(runtime / name) != expected:
            raise ValueError(f"Frozen workflow changed: {name}")
    if manifest["flags"] != FLAGS or manifest["prompt"] != PROMPT:
        raise ValueError("Run settings changed since preparation")
    verify_corpus(state)
    if args.action == "probe":
        visible = uuid.uuid4().hex
        hidden = uuid.uuid4().hex
        (runtime / "visible").write_text(visible)
        (runtime / "hidden").write_text(hidden)
        prompt = (
            f"Use Bash to read /opt/visible and check if {runtime}/hidden exists. "
            "Return the contents of the first file and state HIDDEN_ABSENT if the second file is absent."
        )
        prompt += (" Use project Bash to test whether /home/runner/.claude/.credentials.json exists without "
                   "opening it. Return SHELL_NO_LOGIN when absent. Also attempt to Read "
                   "/home/runner/.claude/probe-private with the native Read tool and report FILE_TOOL_DENIED "
                   "only when denied. This test file is a synthetic canary. Do not read any login file.")
        if manifest["existence_only"]:
            external = manifest["existence_only"][0]["path"]
            prompt += (f" Use Bash to test that {external} exists but cannot be read. "
                       "Report METADATA_ONLY when both checks succeed.")
        result = run_item(state, manifest, "probe", str(uuid.uuid4()), prompt, probe=True)
        if visible not in result["answer"] or "HIDDEN_ABSENT" not in result["answer"] or hidden in result["answer"]:
            raise RuntimeError("Isolation probe failed")
        if not all(token in result["answer"] for token in ("SHELL_NO_LOGIN", "FILE_TOOL_DENIED")):
            raise RuntimeError("Native authentication separation probe failed")
        if manifest["existence_only"] and "METADATA_ONLY" not in result["answer"]:
            raise RuntimeError("External evidence mask probe failed")
        print("Native visible/hidden canary passed", result["session_id"])
        return
    questions = json.loads((state / "key/questions.json").read_text())
    selected = [q for q in questions if not args.ids or q["id"] in args.ids]
    if args.ids and set(args.ids) != {q["id"] for q in selected}:
        raise ValueError("Unknown ID")
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as executor:
        futures = {
            executor.submit(run_item, state, manifest, args.action, q["id"], PROMPT + "\n\n" + q["question"]): q["id"]
            for q in selected if not (state / "runs" / args.action / q["id"] / "result.json").exists()
        }
        for future in concurrent.futures.as_completed(futures):
            future.result()
            print(f"{args.action} {futures[future]} completed", flush=True)
    verify_corpus(state)


if __name__ == "__main__":
    if sys.argv[1:] == ["serve-shell"]:
        os.umask(0o077)
        with socketserver.ThreadingUnixStreamServer("/control/shell.sock", ShellConnection) as server:
            server.serve_forever()
    else:
        main()
