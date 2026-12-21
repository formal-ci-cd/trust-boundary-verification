"""Counterbalance the two verification commands for five frozen synthetic cases."""

import argparse
import resource
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

PIN = "d41dc489f34f5a6d412136f0aecafb876509b298579094bc752ab389c51c7ac6"
LIMITS = {"full": 3600, "coi": 750}


def one(item):
    i, k, root, prev, audit, deadline = item
    import long159 as x

    ref = x.read(prev / "results.json")["rows"][k]
    model = prev / k / "probe.smv"
    x.require(
        x.digest(model) == ref["model"]
        and ref["totality"] == "total"
        and ref["coi"]["answer"] == ref["expected"],
        "cohort",
    )
    folder = root / k
    if not audit:
        folder.mkdir()
    sequence = (
        ["full", "coi", "coi", "full"] if i < 3 else ["coi", "full", "full", "coi"]
    )
    runs = []
    for j, mode in enumerate(sequence):
        x.LIMIT = LIMITS[mode]
        if not audit:
            x.require(time.time() + x.LIMIT < deadline, "window closed")
        target = folder / f"{j}-{mode}"
        result = x.trial(target, model, mode == "coi", audit)
        x.require(
            (target / "commands").read_bytes()
            == (prev / k / mode / "commands").read_bytes(),
            k,
        )
        runs.append({"mode": mode, **result})
        print(k, j, mode, result["status"], result["answer"], result["ms"], flush=True)
    return k, {"expected": ref["expected"], "model": ref["model"], "runs": runs}


def main():
    p = argparse.ArgumentParser()
    for s in ["repo", "prev", "dest"]:
        p.add_argument(s, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--stop-epoch", type=int, default=0)
    a = p.parse_args()
    sys.path.insert(0, str(a.repo.resolve() / "experiments/provenance/v159"))
    import long159 as x

    prev = a.prev.resolve()
    x.require(x.digest(prev / "results.json") == PIN, "pin")
    before = x.read(prev / "results.json")
    x.require(x.digest(Path(shutil.which("NuSMV"))) == before["solver"], "solver")
    ids = sorted(
        k for k, r in before["rows"].items() if r["full"]["status"] == "timeout"
    )
    x.require(len(ids) == 5, "size")
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    if not a.audit:
        a.dest.mkdir()
    args = [
        (i, k, a.dest.resolve(), prev, a.audit, a.stop_epoch) for i, k in enumerate(ids)
    ]
    with ProcessPoolExecutor(max_workers=5) as pool:
        rows = dict(pool.map(one, args))
    result = {"solver": before["solver"], "prior": PIN, "limits": LIMITS, "rows": rows}
    path = a.dest / "results.json"
    if not a.audit:
        x.emit(path, result)
    x.require(x.read(path) == result, "results")
    print("verified", len(rows), flush=True)


if __name__ == "__main__":
    main()
