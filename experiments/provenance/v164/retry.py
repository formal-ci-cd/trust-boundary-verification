"""Replay just the five timed out synthetic full-state queries, with identical commands."""

import argparse
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PIN = "d41dc489f34f5a6d412136f0aecafb876509b298579094bc752ab389c51c7ac6"
LIMIT = 10800


def main(a):
    sys.path.insert(0, str(a.repo.resolve() / "experiments/provenance/v159"))
    import long159 as exp

    base = a.old.resolve()
    d = a.dest.resolve()
    if not a.audit:
        d.mkdir()
    exp.require(exp.digest(base / "results.json") == PIN, "v159")
    old = exp.read(base / "results.json")
    exp.require(exp.digest(Path(shutil.which("NuSMV"))) == old["solver"], "solver")
    exp.require(exp.digest(base / "plan.json") == old["plan"], "plan")
    exp.LIMIT = LIMIT
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    ids = [k for k, r in old["rows"].items() if r["full"]["status"] == "timeout"]
    exp.require(len(ids) == 5, "subset")

    def one(k):
        oldrow = old["rows"][k]
        model = base / k / "probe.smv"
        exp.require(
            exp.digest(model) == oldrow["model"] and oldrow["totality"] == "total", k
        )
        for mode in ["full", "coi"]:
            exp.require(
                exp.trial(base / k / mode, model, mode == "coi", True) == oldrow[mode],
                k,
            )
        res = exp.trial(d / k, model, False, a.audit)
        exp.require(
            (d / k / "commands").read_bytes()
            == (base / k / "full/commands").read_bytes(),
            k,
        )
        status = "unknown"
        if res["status"] == "ok":
            status = (
                "agree"
                if res["answer"] == oldrow["expected"] == oldrow["coi"]["answer"]
                else "mismatch"
            )
        print(k, res["status"], status, flush=True)
        return {
            "full": res,
            "coi": oldrow["coi"]["answer"],
            "expected": oldrow["expected"],
            "model": oldrow["model"],
            "status": status,
        }

    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = dict(zip(ids, pool.map(one, ids), strict=True))
    report = {"limit": LIMIT, "pin": PIN, "solver": old["solver"], "rows": rows}
    if not a.audit:
        exp.emit(d / "results.json", report)
    exp.require(exp.read(d / "results.json") == report, "report")
    print("verified", len(rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("repo", "old", "dest"):
        p.add_argument(arg, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
