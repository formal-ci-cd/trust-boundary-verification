"""Recheck activation only. Deeper loop-free SAT non-witnesses stay inconclusive."""

import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from collections import Counter
from activation import request
from cohort_v3 import digest, load
from consistency_audit import validate, logs
from edge import sha
from levels import save
from receipt_audit import audit
from trace_replay import inspect

COMMAND = request(64).replace(b"v3_created", b"v3_received")


def select(root):
    summary, rows = audit(root)
    validate(
        summary == load(Path(__file__).with_name("receipt-results.json")),
        "original evidence changed",
    )
    chosen = {}
    for name, offset, n in [("whole", 0, 13), ("named", 1000, 1)]:
        subset = [
            r["id"]
            for r in rows[name]
            if r["existence"] == "unknown" and r["invariant"] == "proved"
        ]
        validate(len(set(subset)) == len(subset) == n, "changed subset")
        for i in subset:
            chosen[i + offset] = root / ("whole" if name == "whole" else "receipt3") / f"{i}.smv"
    validate(len({i % 1000 for i in chosen}) == 13, "different overlap")
    return chosen


def read(data, code, model):
    text = data.decode(errors="replace").replace("NuSMV > ", "")
    if code or re.search(
        r"error|undefined|aborting|not well typed|cannot assign|unknown command", text, re.I
    ):
        return "unknown", None
    if re.findall(r"^(LIVE|COMPLETE) *$", text, re.M) != ["LIVE", "COMPLETE"]:
        return "unknown", None
    if (
        "-- no counterexample found with bound 64 and no loop" in text
        and "-- specification" not in text
    ):
        return "unconfirmed", None
    try:
        depth, _ = inspect(model, data, 64)
    except (ValueError, KeyError, UnicodeError):
        return "unknown", None
    return "present", depth


def prepare(root, dest):
    chosen = select(root)
    dest.mkdir()
    for name, expected in [("normal", "present"), ("skip", "unconfirmed")]:
        wd = root / "receipt3" / name
        p = subprocess.run(
            ["NuSMV", "-int"], cwd=wd, input=COMMAND, capture_output=True, timeout=90
        )
        log = p.stdout + p.stderr
        (dest / f"{name}.log").write_bytes(log)
        result = read(log, p.returncode, (wd / "model.smv").read_text())
        print(name, result)
        validate(result[0] == expected, "invalid control")
    for i, path in chosen.items():
        shutil.copyfile(path, dest / f"{i}.smv")
    (dest / "commands").write_bytes(COMMAND)
    (dest / "order").write_text(
        "".join(f"{i}\n" for i in sorted(chosen, key=lambda x: -chosen[x].stat().st_size))
    )
    entries = [dest / "commands", dest / "order", *sorted(dest.glob("*.smv"))]
    with (dest / "SHA256SUMS").open("x") as f:
        for path in entries:
            print(digest(path), "", path.name, file=f)
    with tarfile.open(dest / "input.tar.gz", "x:gz") as t:
        for path in [*entries, dest / "SHA256SUMS"]:
            t.add(path, arcname=path.name)
    print(digest(dest / "SHA256SUMS"))


def finish(root):
    chosen = select(root)
    folder = root / "deep-receipt2"
    validate(
        digest(folder / "SHA256SUMS")
        == "48dddd99479f25d967f22ae8a6e1136320100f2a172e02661d89b60889c9f474",
        "request manifest",
    )
    for line in (folder / "SHA256SUMS").read_text().splitlines():
        h, name = line.split()
        validate(digest(folder / name) == h, "file change")
    validate((folder / "commands").read_bytes() == COMMAND, "probe change")
    validate(
        sorted(map(int, (folder / "order").read_text().split())) == sorted(chosen), "missing item"
    )
    for label, want in [("normal", "present"), ("skip", "unconfirmed")]:
        probe = read(
            (folder / f"{label}.log").read_bytes(),
            0,
            (root / "receipt3" / label / "model.smv").read_text(),
        )
        validate(probe[0] == want, "changed control")
    archive = root / "deep-traces.tgz"
    data = logs(archive, [{"id": i} for i in chosen])
    counts = load(Path(__file__).with_name("receipt-results.json"))
    report = {"archive": digest(archive)}
    details = {}
    for key in ("whole", "named"):
        joint = Counter(counts[key]["joint"])
        outcomes = Counter()
        exits = Counter()
        depths = []
        for i, path in chosen.items():
            if (i >= 1000) != (key == "named"):
                continue
            validate(digest(path) == digest(folder / f"{i}.smv"), "model changed")
            timing, hashline = data[f"{i}/status"].decode().splitlines()
            code, seconds = map(int, timing.split())
            raw = data[f"{i}/solver.log"]
            validate(sha(raw) == hashline.split()[0], "trace mismatch")
            result, first = read(raw, code, path.read_text())
            details[i] = dict(
                code=code, seconds=seconds, trace=sha(raw), status=result, first=first
            )
            outcomes[result] += 1
            exits[str(code)] += 1
            if result == "present":
                depths.append(first)
                joint["proved/unknown"] -= 1
                joint["proved/present"] += 1
        validate(
            sum(joint.values()) == counts[key]["count"] and min(joint.values()) >= 0,
            "invalid classification",
        )
        report[key] = dict(
            answers=dict(outcomes),
            exit_codes=dict(exits),
            combined=dict(joint),
            shortest=min(depths, default=None),
            longest=max(depths, default=None),
        )
    return report, details


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(*map(Path, sys.argv[2:]))
        sys.exit(0)
    if sys.argv[1] != "audit":
        raise ValueError("expected prepare or audit")
    summary, records = finish(Path(sys.argv[2]))
    if len(sys.argv) > 3:
        out = Path(sys.argv[3])
        out.mkdir()
        save(out / "summary.json", summary)
        save(out / "details.json", records)
    else:
        validate(
            load(Path(__file__).with_name("receipt-additional.json")) == summary, "changed answers"
        )
    print(summary)
