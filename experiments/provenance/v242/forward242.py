"""Replay the original eight grouped formulas in a static per-job order."""

import resource
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v216"))
from timing import parse_results, read, record, require, stage, trial

sys.path.insert(0, str(V / "v222"))
from extended import registry

LIMIT = 10800


def solve(d, mode, labels, audit, end):
    args = [
        "NuSMV",
        "-dcx",
        "-i",
        "byjob.ord",
        *(["-coi"] if mode == "coi" else []),
        "queries.smv",
    ]
    r = trial(d, args, mode, LIMIT, audit, end)
    body = (d / (mode + ".log")).read_text(errors="replace")
    obs = parse_results(r, body, labels)
    if "Out of memory allocating" in body:
        obs.update(status="oom", answers=None)
    obs.update(exit=r["exit"], timeout=r["timeout"])
    return obs


def main(src, d, end, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    raw = registry(src)
    rows = read(src / "rows.json")
    prev = read(V / "v216/timings.json")
    if not audit:
        require(time.time() + LIMIT + 90 < end, "time")
        d.mkdir()
    tests = {}
    out = {}
    for k, r in sorted(rows.items()):
        if not k.startswith(("24-", "28-", "31-")):
            continue
        labels, rec = stage(src / k, d / k, k, r, audit)
        require(
            rec["bits"] == prev[k]["bits"]
            and rec["probe"] == prev[k]["probe"]
            and rec["old"] == prev[k]["old"],
            "same baseline",
        )
        if "order_hash" in prev[k]:
            require(prev[k]["order_hash"] == rec["order_hash"], "order")
        out[k] = rec
        for mode in ["all", "coi"]:
            case = raw[f"{k}-{mode}"]
            require(labels == case["tags"] and len(labels) == 9, "queries")
            tests[k, mode] = labels
    require(len(tests) == 12, "trials")
    with ThreadPoolExecutor(12) as pool:
        pending = {
            pool.submit(solve, d / k, mode, tags, audit, end): (k, mode)
            for (k, mode), tags in tests.items()
        }
        for job in as_completed(pending):
            k, mode = pending[job]
            item = out[k][mode] = job.result()
            if not audit:
                print(
                    k,
                    mode,
                    item["status"],
                    item["ms"],
                    item["answers"] == raw[f"{k}-{mode}"]["answers"],
                    flush=True,
                )
    record(d / "results.json", out, audit)
    print(
        "trials",
        len(tests),
        "matched",
        sum(out[k][m]["answers"] == raw[f"{k}-{m}"]["answers"] for k, m in tests),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), "--audit" in sys.argv)
