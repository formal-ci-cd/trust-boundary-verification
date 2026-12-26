"""Repeat every small case with matched dispatch rather than separately timed sweeps."""

import gzip
import resource
import shutil
import sys
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v528"))
from paired528 import (
    ARMS,
    PINS,
    ROUNDS,
    check_layout,
    combine,
    encode,
    pack,
    ref,
    require,
    sha,
    trial,
)
from threshold516 import cases, read


def meta():
    return {"tools": PINS, "plan": sha((D / "plan.md").read_bytes())}


def check(doc):
    require(doc["meta"] == meta() and len(doc["rounds"]) == ROUNDS, "protocol")
    for g in ("pilot", "rest"):
        prev = read((V / f"v516/{g}.json").read_bytes())["rows"]
        short = ref.load(V / f"v521/{g}.json.gz")["rows"]
        counts = Counter()
        ratios = defaultdict(list)
        delays = []
        for trial_rows in doc["rounds"]:
            require(
                trial_rows.keys() == {"pilot", "rest"}
                and trial_rows[g].keys() == prev.keys() == cases(g).keys(),
                g,
            )
            for n, arms in trial_rows[g].items():
                old = prev[n]
                require(set(arms) == set(ARMS), n)
                delays.append(
                    abs(arms["direct"]["start_ns"] - arms["filtered"]["start_ns"]) / 1e6
                )
                times = {}
                for mode, r in arms.items():
                    require(
                        all(
                            old[t] == r[t]
                            for t in ("inputs", "raw", "model", "mapping")
                        ),
                        n,
                    )
                    stages = r["stages"] if mode == "filtered" else [r]
                    for s in stages:
                        check_layout(s, "layout")
                        if "layout" in s:
                            require(s["layout"] == old["layout"], n)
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
                        counts[mode + "_unknown"] += 1
                        continue
                    require(
                        all(
                            not s["exit"] and not s["timeout"] and s["elapsed_ms"] > 0
                            for s in stages
                        ),
                        n,
                    )
                    if mode == "filtered":
                        require(
                            len(stages) == 2
                            and r["core"] == short[n]["core"]
                            and pack(
                                combine(
                                    len(cases(g)[n][0]),
                                    *[t["positive"] for t in stages],
                                )
                            )
                            == r["positive"],
                            n,
                        )
                    require(r["positive"] == old["positive"], n)
                    times[mode] = sum(t["elapsed_ms"] for t in stages)
                if len(times) == 2:
                    ratio = times["filtered"] / times["direct"]
                    ratios[n].append(ratio)
                    counts.update(
                        pairs=1, matched=len(old["positive"]), shorter=int(ratio < 1)
                    )
        all4 = [median(v) for v in ratios.values() if len(v) == ROUNDS]
        print(
            g,
            counts,
            len(all4),
            sum(t < 1 for t in all4),
            median(all4) if all4 else None,
            max(delays),
            flush=True,
        )


def run(work, b):
    require(
        [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))] == PINS, "pins"
    )
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    tasks = [(g, n, case) for g in ("pilot", "rest") for n, case in cases(g).items()]
    doc = {"meta": meta(), "rounds": []}
    for i in range(ROUNDS):
        d = work / str(i)
        d.mkdir()
        rows = {"pilot": {}, "rest": {}}
        with ThreadPoolExecutor(40) as pool:
            jobs = {}
            for g, n, case in tasks:
                sync = threading.Barrier(2)
                for arm in ARMS if not i % 2 else ARMS[::-1]:
                    jobs[pool.submit(trial, d, b, n, arm, sync, case)] = g, n, arm
            for future in as_completed(jobs):
                g, n, arm = jobs[future]
                rows[g].setdefault(n, {})[arm] = future.result()
        with (d / "round.json.gz").open("xb") as f:
            f.write(gzip.compress(encode(rows), mtime=0))
        doc["rounds"].append(rows)
        print("round", i + 1, flush=True)
        tasks.reverse()
    path = work / "results.json.gz"
    with path.open("xb") as f:
        f.write(gzip.compress(encode(doc), mtime=0))
    check(ref.load(path))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(ref.load(D / "results.json.gz"))
    else:
        run(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
