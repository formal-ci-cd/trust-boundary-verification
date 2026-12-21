"""Check all unique subjects and replay one reduced trace for each original positive."""

from pathlib import Path
import argparse, sys, threading, resource, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v146"))
from replay146 import read, emit, digest, require, execute, check_solver, TARGET, WRITE
from compare126 import NAMES, solve


def run(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))
    s = a.source
    folder = s / "present"
    ref = read(V / "v131/summary.json")["present"]
    require(
        digest(s / "present.json") == ref["plan"]
        and digest(folder / "rows.json") == ref["rows"],
        "archive",
    )
    plan = read(s / "present.json")
    raw = read(folder / "rows.json")
    groups = {}
    for k, r in sorted(plan.items()):
        if r["setting"] == "off":
            continue
        ident = (tuple(sorted(r["files"].items())), tuple(r["opts"]))
        keep = groups.setdefault(ident, k)
        require(
            all(raw[k][n] == raw[keep][n] for n in ["model", "mapping", "full"]), "same"
        )
    keys = list(groups.values())
    require(
        len(keys) == 6688 and sum(raw[k]["full"][2] == "reach" for k in keys) == 232,
        "cohort",
    )
    if a.small:
        selected = {}
        for k in keys:
            r = plan[k]
            selected.setdefault(
                (r["opaque"], r["section"], tuple(raw[k]["full"]), r["setting"]), k
            )
        keys = list(selected.values())
    d = a.out / ("pilot" if a.small else "panel")
    if not a.audit:
        d.mkdir()

    def check(k):
        r = raw[k]
        info = plan[k]
        path = folder / k
        model = path / "pair.smv"
        require(
            digest(model) == r["model"]
            and digest(path / "pair.smv.map.json") == r["mapping"]
            and r["status"] == "match"
            and r["full"] == r["fast"]["answer"],
            "model",
        )
        terms = {"initial": "TRUE", **{n: n for n in NAMES}}
        sol = solve(d / k, model, terms, "backward", 120, a.audit)
        ans = (
            [sol["answer"][n] for n in NAMES]
            if not sol["exit"]
            and not sol["timeout"]
            and sol["answer"]["initial"] == "reach"
            else ["unknown"] * 4
        )
        row = dict(
            checked=sol,
            compared=ans == r["full"],
            reference=r["full"],
            opaque=info["opaque"],
        )
        if r["full"][2] == "reach":
            goal = WRITE if r["full"][3] == "reach" else TARGET
            row["witness"] = execute(folder, d / k / "source", k, goal, a.audit, info)
        return row

    results = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {
            pool.submit(check, k): k
            for k in sorted(keys, key=lambda k: raw[k]["full"][2] != "reach")
        }
        for i, f in enumerate(as_completed(tasks), 1):
            results[tasks[f]] = f.result()
            if i % 256 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(v["compared"] for v in results.values()),
                    flush=True,
                )
    emit(d / "rows.json", results)
    counts = Counter()
    failures = {}
    for k, t in results.items():
        counts["all"] += 1
        counts["equal"] += t["compared"]
        if not t["compared"]:
            failures[k] = "different or incomplete"
        if "witness" not in t:
            continue
        x = t["witness"]
        counts["positive"] += 1
        counts[x["status"]] += 1
        if x["status"] != "verified":
            failures[k] = x["status"]
        else:
            counts["write"] += x["goal"] == WRITE
            counts["opaque"] += t["opaque"]
            counts["writer_opaque"] += t["opaque"] and x["goal"] == WRITE
            counts["upstream_failed"] += x["witness"]["exit"] == "failed"
            counts["bad_trace_rejected"] += 1
    emit(
        d / "summary.json",
        dict(counts=counts, rows=digest(d / "rows.json"), failures=failures),
    )
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("source", "out"):
        p.add_argument(n, type=Path)
    for n in ("audit", "small"):
        p.add_argument("--" + n, action="store_true")
    p.add_argument("--workers", type=int, default=20)
    run(p.parse_args())
