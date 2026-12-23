"""Compare grouped and dynamic BDD trials within and across forward settings."""

import math
import sys
from itertools import combinations
from pathlib import Path
from statistics import median

from skip286 import CAP, PIN, V, design, frozen, read, require, sha

P = Path(__file__).resolve().parent


def measure(path, skip, small=False):
    data = read(path.read_bytes())
    panel = design()
    require(data["pin"] == sha(frozen(panel)) == PIN, "panel")
    if small:
        panel = {k: r for k, r in panel.items() if r["args"][0] <= 4}
    rows = data["rows"]
    require(rows.keys() == panel.keys(), "coverage")
    summary = {}
    for tag in ["dynamic", "grouped"]:
        group = {}
        times = []
        rejected = {}
        rss = []
        cpu = []
        capped = []
        limits = []
        earlier = []
        for k, v in rows.items():
            q = v[tag]
            flags = ["-dynamic"] if tag == "dynamic" else ["-i", "byjob.ord"]
            args = [
                "NuSMV",
                "-ctt",
                "-dcx",
                *(["-df"] if skip else []),
                *flags,
                "probe.smv",
            ]
            limit = q["limit"]
            require(
                q["args"] == args and 0 <= limit <= (CAP if skip else CAP * 2), (k, tag)
            )
            limits.append(limit)
            if not limit:
                require(q.get("unknown") == "not-started" and "answers" not in q, k)
                rejected[k] = q["unknown"]
                continue
            for t in ("cpu_ms", "elapsed_ms", "rss_bytes"):
                require(math.isfinite(q[t]) and q[t] >= 0, (k, t))
            require(
                q["elapsed_ms"] > 0 and q["rss_bytes"] > 0 and len(q["log"]) == 64, k
            )
            rss.append(q["rss_bytes"] / 2**20)
            cpu.append(q["cpu_ms"] / 1000)
            if "unknown" in q:
                require(
                    "answers" not in q and q["timeout"] == (q["unknown"] == "timeout"),
                    k,
                )
                rejected[k] = q["unknown"]
                if limit < CAP:
                    earlier.append(k)
                continue
            require(
                q["exit"] == 0
                and not q["timeout"]
                and len(q["answers"]) == 9
                and all(type(v) is bool for v in q["answers"]),
                k,
            )
            require(q["answers"] == panel[k]["expected"], (k, tag, "expected"))
            elapsed = q["elapsed_ms"] / 1000
            group[k] = elapsed
            times.append(elapsed)
            if elapsed <= CAP:
                capped.append(k)
        summary[tag] = {
            "within_6h": len(capped),
            "finished": len(group),
            "answered": 9 * len(group),
            "missing": rejected,
            "early_abort": earlier,
            "limits_seconds": [min(limits), max(limits)],
            "rss_max_mib": round(max(rss), 3),
            "cpu_total_s": round(sum(cpu), 2),
            "completed_max_s": round(max(times), 3),
            "completed_median_s": round(median(times), 3),
        }
    return data, summary


def paired(key1, key2, both):
    names = []
    values = []
    x, m = key1.split("_")
    y, n = key2.split("_")
    for k, u in both[x].items():
        v = both[y][k]
        require(all(u[t] == v[t] for t in ["model", "probe", "order", "variables"]), k)
        a, b = u[m], v[n]
        if "answers" not in a or "answers" not in b:
            continue
        require(a["answers"] == b["answers"], k)
        names.append(k)
        if max(a["elapsed_ms"], b["elapsed_ms"]) <= CAP * 1000:
            values.append(a["elapsed_ms"] / b["elapsed_ms"])
    return {
        "both_finished": len(names),
        "agreements": 9 * len(names),
        "within_6h": len(values),
        "ratio_median": round(median(values), 4) if values else None,
        "denominator_faster": sum(x > 1 for x in values),
    }


def report(a, b, small=False):
    f, fs = measure(a, False, small)
    s, ss = measure(b, True, small)
    require(f["meta"] == s["meta"], "same tools")
    both = {"forward": f["rows"], "skip": s["rows"]}
    metrics = {
        f"{x}/{y}": paired(x, y, both)
        for x, y in combinations(
            ["forward_dynamic", "forward_grouped", "skip_dynamic", "skip_grouped"], 2
        )
    }
    union = set()
    common = set(both["forward"])
    for rows in both.values():
        for t in ("dynamic", "grouped"):
            done = {k for k, v in rows.items() if "answers" in v[t]}
            union |= done
            common &= done
    return {
        "hashes": [sha(p.read_bytes()) for p in [a, b]],
        "unique": len(union),
        "all_four": len(common),
        "forward": fs,
        "skip": ss,
        "comparisons": metrics,
    }


if __name__ == "__main__":
    if len(sys.argv) > 2:
        a, b = map(Path, sys.argv[1:3])
        print(report(a, b, True)["all_four"])
    else:
        r = report(V / "v276/results.json", P / "results.json")
        path = P / "summary.json"
        if "--save" in sys.argv:
            with path.open("xb") as f:
                f.write(frozen(r))
        require(read(path.read_bytes()) == r, "report")
        print(r["unique"], r["all_four"])
