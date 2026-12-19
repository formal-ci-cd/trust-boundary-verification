"""Replay exactly the BDD input streams with NuSMV -dynamic and retain both attempts."""

import argparse
import shutil
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path

from study50 import digest, read, write, require, named, verify

ARGV = ["NuSMV", "-dynamic", "-int"]


def run(a, label):
    src = a.out / "first" / label
    dest = a.out / a.phase / label
    prior = read(src / "row.json")
    limit = 90 if a.phase == "dynamic" else 1800
    if not a.replay:
        dest.mkdir(parents=True)
        for name, key in [("q.smv", "model"), ("commands", "commands")]:
            shutil.copyfile(src / name, dest / name)
            require(digest(dest / name) == prior[key], "pinned")
        raw = named.run_process(
            ARGV, dest, dest / "result.log", dest / "commands", limit
        )
        raw.update({k: prior[k] for k in ("base", "commands", "model", "terms")})
        raw.update(
            argv=ARGV,
            limit=limit,
            answers=named.decode(
                (dest / "result.log").read_text(errors="replace"),
                ["initial", label.split("/")[-1]],
                raw["timeout"] or raw["exit"],
            ),
        )
        write(dest / "row.json", raw)
    r = read(dest / "row.json")
    require(
        r["argv"] == ARGV
        and r["limit"] == limit
        and all(r[k] == prior[k] for k in ("terms", "model", "base", "commands")),
        "replay",
    )
    checked = verify(a, label.split("/"))
    if not a.replay:
        print(label, checked["status"], checked["elapsed_ms"], flush=True)
    return checked


def main(a):
    src = read(a.out / "first.json")
    require(src["solver"] == digest(Path(shutil.which("NuSMV"))), "solver")
    select = sorted(k for k in src["records"] if "/backward/" in k)
    require(len(select) == 64, "grid")
    a.cases = {}
    for k in select:
        key, _, term = k.split("/")
        row = read(a.out / "first" / k / "row.json")
        require(
            row["model"] == src["records"][k]["model"]
            and row["base"] == src["cases"][key]["model"],
            "model",
        )
        a.cases.setdefault(key, ({},))[0][term] = row["terms"][term]
    a.audit = True
    for phase in ("dynamic", "dynamic-long"):
        a.phase = phase
        with ThreadPoolExecutor(a.workers) as pool:
            records = dict(
                zip(select, pool.map(lambda k: run(a, k), select), strict=True)
            )
        out = dict(
            solver=src["solver"],
            binary=src["binary"],
            records=records,
            argv=ARGV,
            counts=Counter(r["status"] for r in records.values()),
        )
        report = a.out / (phase + ".json")
        if not a.replay:
            write(report, out)
        require(read(report) == out, "audit")
        print(phase, out["counts"], flush=True)
        require(set(out["counts"]) <= {"match", "timeout"}, "inspect")
        select = [k for k, r in records.items() if r["status"] == "timeout"]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--replay", action="store_true")
    main(p.parse_args())
