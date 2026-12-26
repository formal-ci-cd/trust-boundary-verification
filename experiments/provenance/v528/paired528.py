"""Matched, co-started, repeated trials of the unconditional absence filter."""

import gzip
import resource
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from threading import Barrier

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / x) for x in ("v521", "v527", "v524")]
from control524 import PINS
from filter521 import (
    check_layout,
    combine,
    encode,
    filter_queries,
    measure,
    one,
    pack,
    ref,
    require,
    sha,
)
from remaining527 import data

TAGS = sorted([*ref.group("pilot"), "0012-free", "0012-always"])
ARMS = ("direct", "filtered")
ROUNDS = 4


def trial(d, b, k, arm, sync, case=None):
    timing = []

    def guarded(*args):
        sync.wait(timeout=180)
        timing.append(time.monotonic_ns())
        return one(*args, limit=900) if arm == "direct" else filter_queries(*args)

    r = measure(
        d,
        b,
        k + "-" + arm,
        case if case is not None else ref.panel()[k][:2],
        False,
        verify=guarded,
    )
    [r["start_ns"]] = timing
    return r


def meta():
    return {"pins": PINS, "plan": sha((D / "plan.md").read_bytes()), "rounds": ROUNDS}


def check(doc):
    require(doc["meta"] == meta() and len(doc["trials"]) == ROUNDS, "plan")
    full, short, older, _ = data()
    counts = Counter()
    ratios = {n: [] for n in TAGS}
    spreads = []
    for rows in doc["trials"]:
        require(
            rows.keys() == set(TAGS) and all(set(rows[n]) == set(ARMS) for n in TAGS),
            "cohort",
        )
        stamps = [r["start_ns"] for arm in rows.values() for r in arm.values()]
        spreads.append((max(stamps) - min(stamps)) / 1e6)
        for n, arms in rows.items():
            recorded = older.get(n, full[n])
            times = {}
            for arm, r in arms.items():
                require(
                    all(
                        recorded[t] == r[t]
                        for t in ("inputs", "raw", "model", "mapping")
                    ),
                    n,
                )
                stages = r["stages"] if arm == "filtered" else [r]
                for s in stages:
                    check_layout(s, "layout")
                    require(
                        s["elapsed_ms"] > 0
                        and s["rss_bytes"] > 0
                        and len(bytes.fromhex(s["log"])) == 32,
                        n,
                    )
                    if "layout" in s:
                        require(s["layout"] == recorded["layout"], n)
                if "unknown" in r:
                    require(
                        "positive" not in r
                        and (
                            r["unknown"] == "budget"
                            or stages[-1]["exit"]
                            or stages[-1]["timeout"]
                        ),
                        n,
                    )
                    counts[arm + "_" + r["unknown"]] += 1
                    continue
                require(all(not s["exit"] and not s["timeout"] for s in stages), n)
                if arm == "filtered":
                    require(
                        len(stages) == 2
                        and pack(combine(4, *[t["positive"] for t in stages]))
                        == r["positive"]
                        and short[n]["core"] == r["core"],
                        n,
                    )
                require(
                    r["positive"] == recorded["positive"] and len(r["positive"]) == 648,
                    n,
                )
                counts[arm] += 1
                counts["verified"] += 648
                times[arm] = sum(x["elapsed_ms"] for x in stages)
            if len(times) == 2:
                ratios[n].append(times["filtered"] / times["direct"])
                counts.update(pairs=1, shorter=int(times["filtered"] < times["direct"]))
    all4 = [median(v) for v in ratios.values() if len(v) == ROUNDS]
    print(
        counts,
        "max dispatch spread ms",
        max(spreads),
        "complete groups",
        len(all4),
        "median of medians",
        median(all4) if all4 else None,
    )
    print({k: (len(v), round(median(v), 3) if v else None) for k, v in ratios.items()})


def run(d, b):
    require(
        [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))] == PINS, "pins"
    )
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    tasks = [(k, a) for k in TAGS for a in ARMS]
    trials = []
    for idx in range(ROUNDS):
        dest = d / str(idx)
        dest.mkdir()
        sync = Barrier(len(tasks))
        rows = {k: {} for k in TAGS}
        with ThreadPoolExecutor(len(tasks)) as pool:
            jobs = {
                (k, arm): pool.submit(trial, dest, b, k, arm, sync) for k, arm in tasks
            }
            for (k, arm), job in jobs.items():
                rows[k][arm] = job.result()
        with (dest / "records.json").open("xb") as f:
            f.write(encode(rows))
        print(
            idx,
            Counter(
                r.get("unknown", "ok") for pair in rows.values() for r in pair.values()
            ),
            flush=True,
        )
        trials.append(rows)
        tasks.reverse()
    doc = {"meta": meta(), "trials": trials}
    p = d / "results.json.gz"
    with p.open("xb") as out:
        out.write(gzip.compress(encode(doc), mtime=0))
    check(ref.load(p))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(ref.load(D / "results.json.gz"))
    else:
        run(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
