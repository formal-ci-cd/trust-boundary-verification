"""Read accepted answers only. Unfinished records stay pending and have no duration or polarity."""

import shutil
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v316"), str(V / "v330")]
from recover316 import (
    CAP,
    EXTRA,
    MODES,
    PIN,
    dump,
    frozen,
    prepare,
    read,
    registry,
    require,
    sha,
    solve,
)
from sweep330 import bench
from test328 import assess, select


def brief(s):
    require(
        s["elapsed_ms"] > 0 and s["rss_bytes"] > 0 and len(s["log"]) == 64, "metrics"
    )
    return {k: v for k, v in s.items() if k not in ("args", "cmd")}


def answer_one(src, k, rec, mode, b):
    w = src / k
    if not (w / (mode + ".json")).exists():
        return {"pending": True, "started": (w / (mode + ".log")).is_file()}
    return brief(solve(w, rec, mode, b, True, CAP))


def answer_many(src, sweep, k, b, row, reduced):
    group = "compact" if reduced else "pilot" if k.startswith("10-") else "full"
    w = sweep / group / k
    if not (w / "row.json").is_file():
        return {"pending": True, "started": (w / "solver.log").is_file()}
    rec = bench(src, sweep / group, b, k, row, group, True)
    return {
        "projection_ms": rec["projection_ms"],
        "order_check_ms": rec["order_check_ms"],
        "probe": rec["probe"],
        **brief(rec["result"]),
    }


def status(r):
    if r.get("pending"):
        return "pending" if r["started"] else "not_started"
    if "unknown" in r:
        return r["unknown"]
    return "answered"


def recount(out, complete=False):
    rep = registry()
    require(out["pin"] == PIN == sha(frozen(rep)) and out["cap"] == CAP, "pin")
    base = read((V / "v328/large.json").read_bytes())
    audit = read((V / "v329/checks.json").read_bytes())
    require(
        base["tools"] == out["tools"] and rep.keys() == out["rows"].keys(), "inventory"
    )
    assess(base, True)
    counters = Counter()
    for k, row in out["rows"].items():
        require(
            [row["model"], row["map"]] == audit["pairs"][k]
            and row["probe"] == base["rows"][k]["source"],
            k,
        )
        require(row["supplement"] == [v for v in MODES if (k, v) in EXTRA], "source")
        require(row["vars"] > 0 and row["build_ms"] > 0, k)
        want = select(rep[k]["args"][-1])
        want.update(
            no_denied_artifact_available=True,
            no_denied_artifact_restored_contents_write=True,
        )
        for m in ("grouped", "single", "compact", "full"):
            r = row[m]
            s = status(r)
            counters[m + "/" + s] += 1
            if s != "answered":
                require("reachable" not in r and "answers" not in r, "non answers")
                if complete:
                    require(not r.get("pending"), "incomplete")
                continue
            require(
                r["exit"] == 0
                and not r["timeout"]
                and r["elapsed_ms"] > 0
                and r["rss_bytes"] > 0
                and len(r["log"]) == 64,
                k,
            )
            if m in MODES:
                require(r["reachable"] is rep[k]["expected"], k)
            else:
                require(r["answers"] == want and len(want) == 29 and not r["errors"], k)
    print(dict(counters))
    return dict(counters)


def main(src, extra, sweep, b, output):
    stamp = [sha(b.read_bytes()), sha(Path(shutil.which("NuSMV")).read_bytes())]
    rows = {}
    for k, row in registry().items():
        info = prepare(src / k, b, row, True)
        if any((k, m) in EXTRA for m in MODES):
            other = prepare(extra / k, b, row, True)
            require(info == {**other, "build_ms": info["build_ms"]}, "identical input")
        info["supplement"] = [m for m in MODES if (k, m) in EXTRA]
        for m in MODES:
            info[m] = answer_one(extra if (k, m) in EXTRA else src, k, info, m, b)
        for m in ("compact", "full"):
            info[m] = answer_many(src, sweep, k, b, row, m == "compact")
        rows[k] = info
    out = {"tools": stamp, "pin": PIN, "cap": CAP, "rows": rows}
    out["counts"] = recount(out)
    dump(output, out)


if __name__ == "__main__":
    if len(sys.argv) == 6:
        main(*(Path(p).resolve() for p in sys.argv[1:]))
    else:
        obj = read(Path(sys.argv[1]).read_bytes())
        require(recount(obj, "--complete" in sys.argv) == obj["counts"], "totals")
