"""Count only probes supported by both initial and totality checks."""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v212"))
from measure212 import PIN as SMALL
from measure212 import encode, plan, read, record, require, sha
from wider import PIN, V, larger


def summarize(ref, pin, meta, rows):
    require(
        meta["pin"] == pin == sha(encode(ref)) and rows.keys() == ref.keys(), "registry"
    )
    require(meta["limit"] == 900 and meta["workers"] == 21, "trial limits")
    counts = Counter()
    unknown = {}
    mismatch = []
    for k, r in sorted(rows.items()):
        require(
            r["variables"] > 0 and r["bytes"] > 0 and r["compile_ms"] > 0, "metadata"
        )
        counts["inputs"] += 1
        results = {}
        for name in ("support", "all", "coi"):
            t = r[name]
            ok = t["status"] == "ok"
            require(t["ms"] > 0 and t["rss"] > 0 and len(t["log"]) == 64, "cost")
            if t["timeout"]:
                require(t["status"] == "timeout", "timeout")
            if ok:
                require(not t["timeout"] and t["exit"] == 0, "status")
                require(
                    len(t["answers"]) == (0 if name == "support" else 8)
                    and all(type(v) is bool for v in t["answers"]),
                    "width",
                )
            else:
                require(t["answers"] is None, "no partial conclusions")
                unknown[k + "-" + name] = t["status"]
            counts[name + "_" + t["status"]] += 1
            if name == "support" or not ok:
                continue
            if r["support"]["status"] != "ok":
                unknown[k + "-" + name] = "support unavailable"
                continue
            results[name] = t["answers"]
            counts[name + "_accepted"] += 1
            if t["answers"] != ref[k]["expected"]:
                mismatch.append(k + "-" + name)
        if len(results) == 2:
            counts["paired"] += 1
            counts["equal"] += results["all"] == results["coi"]
        if results:
            counts["any"] += 1
    return {"counts": counts, "unknown": unknown, "mismatch": mismatch}


def display(rows):
    for key, row in sorted(rows.items()):
        cells = [key, str(row["variables"]), f"{row['compile_ms']:.2f}"]
        for m in ("support", "all", "coi"):
            d = row[m]
            cells.append(
                ("" if d["status"] == "ok" else d["status"] + " ")
                + f"{d['ms'] / 1000:.3f} ({d['rss'] / 2**20:.1f})"
            )
        print("|" + "|".join(cells) + "|")


def check(folder, src=None, publish=False):
    ref, pin = (plan(), SMALL) if folder == "v212" else (larger(), PIN)
    directory = V / folder
    if src:
        for file in ["rows.json", "metadata.json"]:
            record(directory / file, read(src / file), not publish)
    rows = read(directory / "rows.json")
    meta = read(directory / "metadata.json")
    report = summarize(ref, pin, meta, rows)
    record(directory / "results.json", report, not publish)
    display(rows)
    print(report["counts"], "mismatch", report["mismatch"])


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for group in ["v212", "v213"]:
            check(group)
    else:
        require(sys.argv[1] in ["v212", "v213"], "panel")
        check(
            sys.argv[1],
            Path(sys.argv[2]) if len(sys.argv) > 2 else None,
            "--record" in sys.argv,
        )
