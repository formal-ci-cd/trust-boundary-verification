"""Run new, bounded activation checks. Never count a missing witness as absence."""

import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from collections import Counter
from pathlib import Path

from check_models import digest, require

# isort: split
from cohort import load
from retry import logs, outcome, request


def chosen(root, which):
    records = load(root / "initial.json")
    targets = {}
    for k in ["save"] if which == "save" else ["object", "member"]:
        for i, r in records[k].items():
            if r["existence"] != "unknown" or r["invariant"] != "proved":
                continue
            f = root / k / (i + ".smv")
            require(digest(f) == r["model"], "stale model")
            targets[int(i) + (1000 if k == "member" else 0)] = f
    return targets


def run(root, control, which, mode):
    files = chosen(root, which)
    req = request(32) if which == "save" else request(64).replace(b"v3_created", b"v3_received")
    d = root / "retry" / which
    if mode == "prepare":
        d.mkdir(parents=True)
        for tag, want in [("normal", "present"), ("skip", "unconfirmed")]:
            path = control / ("save" if which == "save" else "") / tag / (which + ".smv")
            wd = d / tag
            wd.mkdir()
            shutil.copyfile(path, wd / "model.smv")
            proc = subprocess.run(
                ["NuSMV", "-int"],
                input=req,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                cwd=wd,
                timeout=90,
                check=False,
            )
            (wd / "solver.log").write_bytes(proc.stdout)
            require(outcome(which, path, proc.stdout, proc.returncode)[0] == want, "control")
        ids = sorted(files, key=lambda i: -files[i].stat().st_size)
        for i in ids:
            shutil.copyfile(files[i], d / f"{i}.smv")
        (d / "commands").write_bytes(req)
        (d / "order").write_text("".join(f"{i}\n" for i in ids))
        entries = [d / "commands", d / "order", *[d / f"{i}.smv" for i in ids]]
        (d / "SHA256SUMS").write_text("".join(digest(f) + "  " + f.name + "\n" for f in entries))
        with tarfile.open(d / "input.tar.gz", "x:gz") as t:
            for f in entries + [d / "SHA256SUMS"]:
                t.add(f, arcname=f.name)
        print(which, len(ids), digest(d / "SHA256SUMS"))
    else:
        require(
            (d / "commands").read_bytes() == req
            and set(map(int, (d / "order").read_text().split())) == set(files),
            "request",
        )
        data = logs(d / "traces.tgz", [{"id": i} for i in files])
        results = {}
        for i, f in files.items():
            require(digest(d / f"{i}.smv") == digest(f), "hash")
            code, elapsed, h, label = data[f"{i}/status"].decode().split()
            log = data[f"{i}/solver.log"]
            require(label == "solver.log" and h == hashlib.sha256(log).hexdigest(), "log drift")
            answer, depth = outcome(which, f, log, int(code))
            results[i] = {
                "model": digest(f),
                "log": h,
                "exit": int(code),
                "seconds": int(elapsed),
                "status": answer,
                "first": depth,
            }
        (d / "answers.json").write_text(json.dumps(results, indent=2))
        print(which, Counter((i >= 1000, r["status"], r["exit"]) for i, r in results.items()))


if __name__ == "__main__":
    for label in ["save", "member"]:
        run(Path(sys.argv[1]), Path(sys.argv[2]), label, sys.argv[3])
