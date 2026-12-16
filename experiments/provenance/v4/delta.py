"""Reuse a solver log only for the same case, query bytes and complete instrumented SMV."""

import json
import shutil
import sys
import tarfile
from collections import Counter
from pathlib import Path

from cohort import COMMANDS, digest, lines, package, require
from inspect_results import read
from trace_replay import inspect


def plan(prev, current, delta):
    delta.mkdir()
    before = lines(prev / "rows.jsonl")
    after = lines(current / "rows.jsonl")
    require(len(before) == len(after) == 500, "cohort")
    entries = []
    for a, b in zip(before, after, strict=True):
        require((a["id"], a["sha"]) == (b["id"], b["sha"]), "row drift")
        old = a.get("solver", {})
        new = b.get("solver", {})
        changes = {}
        i = b["id"]
        for k, cmd in COMMANDS.items():
            key = k + "_sha"
            if key not in new:
                continue
            require(
                (prev / k / "commands").read_bytes()
                == (current / k / "commands").read_bytes()
                == cmd,
                "commands",
            )
            src = current / k / f"{i}.smv"
            require(digest(src) == new[key], "digest")
            if new[key] != old.get(key):
                target = delta / k / src.name
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(src, target)
                changes[key] = new[key]
        if changes:
            entries.append({"id": i, "solver": changes})
    (delta / "rows.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    for k in COMMANDS:
        if (delta / k).exists():
            package(delta, k, entries)


def finish(prev, current, delta, logs):
    summary = {}
    for k in COMMANDS:
        primary = read(prev, logs, k)
        extra = read(delta, logs / "delta", k) if (delta / k).exists() else {}
        ids = (current / k / "order").read_text().splitlines()
        require(len(set(ids)) == len(ids) and set(extra) <= set(ids), "duplicate or missing")
        data = {}
        for i in ids:
            new = i in extra
            record = (extra if new else primary)[i]
            src = current / k / (i + ".smv")
            require(record["model"] == digest(src), "log source mismatch")
            if k != "save" and record["existence"] == "present":
                with tarfile.open((logs / "delta" if new else logs) / (k + ".tgz")) as t:
                    log = t.extractfile("./" + i + "/solver.log").read()
                record["witness"] = inspect(src.read_text(), log)
            data[i] = dict(record, rerun=new)
        require(
            set(ids)
            == {
                str(r["id"])
                for r in lines(current / "rows.jsonl")
                if k + "_sha" in r.get("solver", {})
            },
            "missing",
        )
        print(
            k,
            len(data),
            len(extra),
            *[
                dict(Counter(r[col] for r in data.values()))
                for col in ["exit", "invariant", "existence"]
            ],
            max(r["seconds"] for r in data.values()),
        )
        summary[k] = data
    (logs / "final.json").write_text(json.dumps(summary, sort_keys=True, indent=2))


if __name__ == "__main__":
    (plan if len(sys.argv) == 4 else finish)(*map(Path, sys.argv[1:]))
