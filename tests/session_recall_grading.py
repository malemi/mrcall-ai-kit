"""Blind a complete native run for semantic grading, then compute paired outcomes."""
import argparse
import hashlib
import json
import os
import secrets
from collections import Counter
from pathlib import Path


FIELDS = ("decision", "rationale", "chronology", "citation")
FLAGS = ("unsupported", "superseded")
ARMS = ("baseline", "treatment")


def read(path):
    return json.loads(path.read_text())


def exclusive_write(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


def blind(root):
    questions = read(root / "key/questions.json")
    ids = {q["id"] for q in questions}
    if len(questions) != 20 or len(ids) != 20:
        raise ValueError("Expected twenty distinct questions")
    answers, mapping, sessions = [], {}, set()
    for arm in ARMS:
        for question in questions:
            qid = question["id"]
            path = root / "runs" / arm / qid / "result.json"
            result = read(path)
            if result["session_id"] in sessions or result["id"] != qid or not result["answer"].strip():
                raise ValueError(f"Invalid native result for {qid}")
            sessions.add(result["session_id"])
            token = secrets.token_hex(12)
            mapping[token] = dict(arm=arm, id=qid, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            answers.append(dict(token=token, id=qid, question=question["question"], answer=result["answer"]))
    secrets.SystemRandom().shuffle(answers)
    out = root / "grading"
    out.mkdir(mode=0o700, exist_ok=False)
    exclusive_write(out / "mapping.json", mapping)
    exclusive_write(out / "blind.json", answers)


def summarize(root):
    out = root / "grading"
    mapping = read(out / "mapping.json")
    grades = read(out / "grades.json")
    if len(mapping) != 40 or len(grades) != 40 or set(mapping) != {g["token"] for g in grades}:
        raise ValueError("Expected a grade for every blinded result")
    pairs = {}
    scored_fields = FIELDS + ("abstention",)
    components = {arm: {field: Counter() for field in scored_fields} for arm in ARMS}
    for grade in grades:
        info = mapping[grade["token"]]
        arm, qid = info["arm"], info["id"]
        path = root / "runs" / arm / qid / "result.json"
        if hashlib.sha256(path.read_bytes()).hexdigest() != info["sha256"]:
            raise ValueError(f"Changed native response for {qid}")
        fields = [grade[field] for field in scored_fields]
        if (all(x is None for x in fields) or any(x is not None and type(x) is not bool for x in fields)
                or any(type(grade[f]) is not bool for f in FLAGS) or not grade["reason"].strip()):
            raise ValueError(f"Invalid adjudication for {qid}")
        for field in components[arm]:
            if grade[field] is not None:
                components[arm][field]["assessed"] += 1
                components[arm][field]["correct"] += grade[field]
        grade["full"] = False not in fields and not any(grade[f] for f in FLAGS)
        pairs.setdefault(qid, {})[arm] = grade
    gains, losses, disqualified = [], [], []
    totals = Counter()
    for qid, pair in sorted(pairs.items()):
        before, after = [pair[a] for a in ARMS]
        for arm in ARMS:
            totals[arm] += pair[arm]["full"]
        if after["full"] and not before["full"]:
            gains.append(qid)
        if before["full"] and not after["full"]:
            losses.append(qid)
        if any(after[f] and not before[f] for f in FLAGS):
            disqualified.append(qid)
    print(json.dumps(dict(totals=totals, gains=gains, losses=losses, ties=len(pairs) - len(gains) - len(losses),
                          new_adverse_flags=disqualified, components=components,
                          score_threshold_met=len(gains) - len(losses) >= 3 and not disqualified), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("blind", "summarize"))
    parser.add_argument("private_state", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    {"blind": blind, "summarize": summarize}[args.operation](args.private_state)
