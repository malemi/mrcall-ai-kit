#!/usr/bin/env python3
"""Build or search the discardable index of a frozen project corpus."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def revision(root):
    return subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"], text=True
    ).strip()


def relative_source(name, kind):
    path = Path(name)
    if path.is_absolute() or path.as_posix() != name or ".." in path.parts:
        raise ValueError(f"Invalid source path: {name}")
    if kind == "markdown" and (name in {"README.md", "AGENTS.md"} or
                               (path.parts[:1] == ("docs",) and path.suffix == ".md")):
        return path
    if kind == "claude-jsonl" and path.parent == Path("history") and path.suffix == ".jsonl":
        return path
    raise ValueError(f"Outside the permitted source types: {name}")


def verified_bytes(root, source):
    path = relative_source(source["path"], source["kind"])
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, flags)
    try:
        for part in path.parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError(f"Expected regular file: {path}")
            data = stream.read()
    finally:
        os.close(directory)
    if sha(data) != source["sha256"]:
        raise ValueError(f"Stale source: {path}")
    return data


def passages(source, data):
    lines = data.decode("utf-8").splitlines()
    if source["kind"] == "claude-jsonl":
        session = Path(source["path"]).stem
        seen = set()
        for number, line in enumerate(lines, 1):
            item = json.loads(line)
            message = item["message"]
            role = message["role"]
            if (item["sessionId"] != session or item["uuid"] in seen or
                    role != item["type"] or role not in {"user", "assistant"} or
                    not isinstance(message["content"], str)):
                raise ValueError(f"Ambiguous or unsupported transcript record at {source['path']}:{number}")
            seen.add(item["uuid"])
            yield number, number, item["timestamp"], role, item["uuid"], message["content"]
        return
    start = 0
    for end in range(len(lines) + 1):
        if end == len(lines) or not lines[end].strip():
            if start < end:
                yield start + 1, end, source.get("timestamp"), "document", "", "\n".join(lines[start:end])
            start = end + 1


def private_parent(index, root):
    parent = index.parent
    if parent.resolve().is_relative_to(root.resolve()) or parent.resolve() != parent.absolute():
        raise ValueError("The index needs a private directory outside the corpus, without symlink components")
    parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = parent.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Index directory must be owned by this user with mode 0700")
    if index.is_symlink() or index.exists() and not index.is_file():
        raise ValueError("Invalid index destination")


def build(args):
    private_parent(args.index, args.root)
    raw = args.build_manifest.read_bytes()
    if not args.manifest_sha256 or sha(raw) != args.manifest_sha256:
        raise ValueError("Frozen manifest digest mismatch")
    manifest = json.loads(raw)
    if manifest["revision"] != revision(args.root) or not manifest["project"]:
        raise ValueError("Project revision differs from frozen manifest")
    fd, filename = tempfile.mkstemp(dir=args.index.parent, prefix=".recall-")
    os.close(fd)
    try:
        with closing(sqlite3.connect(filename)) as db:
            db.executescript("""
                PRAGMA temp_store=MEMORY;
                CREATE TABLE manifest (body TEXT NOT NULL);
                CREATE VIRTUAL TABLE passage USING fts5(
                    body, path, first UNINDEXED, last UNINDEXED, stamp UNINDEXED,
                    role UNINDEXED, record_id UNINDEXED
                );
            """)
            db.execute("INSERT INTO manifest VALUES (?)", (raw.decode(),))
            seen = set()
            count = 0
            for source in manifest["sources"]:
                name = source["path"]
                if name in seen:
                    raise ValueError(f"Duplicate source: {name}")
                seen.add(name)
                for first, last, stamp, role, record_id, body in passages(source, verified_bytes(args.root, source)):
                    db.execute("INSERT INTO passage VALUES (?,?,?,?,?,?,?)",
                               (body, name, first, last, stamp, role, record_id))
                    count += 1
            if not count:
                raise ValueError("No passages in frozen manifest")
            db.commit()
        os.replace(filename, args.index)
    finally:
        Path(filename).unlink(missing_ok=True)
    print(f"Indexed {count} passages from {len(seen)} sources for {manifest['project']} at {manifest['revision']}.")


def search(args):
    words = " ".join(args.query).split()
    if not words:
        raise ValueError("Enter one or more search terms")
    match = " AND ".join('"' + word.replace('"', '""') + '"' for word in words)
    if args.index.is_symlink():
        raise ValueError("Index symlink refused")
    uri = args.index.absolute().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        manifest = json.loads(db.execute("SELECT body FROM manifest").fetchone()[0])
        if revision(args.root) != manifest["revision"]:
            raise ValueError("Current project revision differs from index")
        for source in manifest["sources"]:
            verified_bytes(args.root, source)
        total = db.execute("SELECT count(*) FROM passage WHERE passage MATCH ?", (match,)).fetchone()[0]
        rows = db.execute("""
            SELECT body,path,first,last,stamp,role,record_id FROM passage
            WHERE passage MATCH ? ORDER BY rank, path, first LIMIT ? OFFSET ?
        """, (match, args.page_size if args.page_size is not None else -1, args.offset))
        print(f"{total} matching passages in {manifest['project']} at {manifest['revision']}.")
        emitted = 0
        for body, name, first, last, stamp, role, record_id in rows:
            print(f"\n{name}:{first}-{last}  {stamp or 'undated'}  {role} {record_id}".rstrip())
            print(body)
            emitted += 1
        if emitted + args.offset < total:
            print(f"\nMore results: rerun with --offset {emitted + args.offset}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--index", type=Path, default=Path(__file__).absolute().with_name("recall.sqlite"))
    parser.add_argument("--build-manifest", type=Path)
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--page-size", type=int)
    parser.add_argument("query", nargs="*")
    args = parser.parse_args()
    if args.offset < 0 or args.page_size is not None and args.page_size <= 0:
        parser.error("Use a nonnegative offset and positive page size")
    os.umask(0o077)
    try:
        if args.build_manifest:
            build(args)
        else:
            search(args)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"recall: {exc}\n")


if __name__ == "__main__":
    main()
