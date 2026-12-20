"""Separately registered negative controls for name and path equality."""

import sys, argparse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from check import sha, read, require, store, trial, PIN, SOLVER
import shutil


def freeze(src, out):
    require(sha(src / "plan.json") == PIN, "original design")
    out.mkdir()
    rows = {}
    for k, r in read(src / "plan.json").items():
        if r["family"] != "fixed":
            continue
        p = src / (k + ".yml")
        require(sha(p) == r["sha"], "source")
        left, right = p.read_text().split("  consume:\n")
        tests = (
            [
                ("prefix", "store/blue", "other/blue"),
                ("suffix", "store/blue", "store/blue-extra"),
            ]
            if r["spec"]["cache"]
            else [("prefix", "name: pkg-blue", "name: other-blue")]
        )
        for mode, old, new in tests:
            require(old in right, "control")
            name = k + "-" + mode
            y = out / (name + ".yml")
            with y.open("x") as f:
                f.write(left + "  consume:\n" + right.replace(old, new))
            oracle = {term: term in ("initial", "saved") for term in r["expected"]}
            rows[name] = dict(r, sha=sha(y), expected=oracle)
    store(out / "plan.json", rows)
    print(len(rows), sha(out / "plan.json"))


def execute(a):
    require(
        sha(a.src / "plan.json") == CONTROL
        and sha(Path(shutil.which("NuSMV"))) == SOLVER,
        "control pin",
    )
    a.binary = a.binary.resolve()
    a.follow = False
    a.plan = read(a.src / "plan.json")
    if not a.audit:
        a.out.mkdir()
    with ThreadPoolExecutor(6) as pool:
        rows = dict(zip(a.plan, pool.map(lambda k: trial(a, k), a.plan), strict=True))
    obj = dict(
        plan=CONTROL,
        binary=sha(a.binary),
        solver=SOLVER,
        rows=rows,
        owners={k: k for k in rows},
    )
    if not a.audit:
        store(a.out / "results.json", obj)
    require(read(a.out / "results.json") == obj, "audit")
    print(len(rows))


CONTROL = "077e73e9671e648f7fb8c998aaa87eee97193b2e1fbb20f51ac362b8448dae44"
if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("src", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--binary", type=Path)
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    if a.binary:
        execute(a)
    else:
        freeze(a.src, a.out)
