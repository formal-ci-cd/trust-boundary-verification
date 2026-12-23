"""Recompute the paired P2 counts and validate all sixteen raw solver runs."""

import sys
from collections import Counter
from pathlib import Path

from receipt import V, larger, read, record, require, sha, single, verify

P = Path(__file__).parent


def summarize(rows, raw=None):
    baseline = read(V / "v213/rows.json")
    panel = {k: r for k, r in larger().items() if r["args"][0] >= 20}
    require(rows.keys() == panel.keys() and len(rows) == 8, "population")
    tally = Counter()
    for key, r in rows.items():
        old = baseline[key]
        require(
            old["support"]["status"] == "ok"
            and old["probes"]["queries"] == r["original"],
            "support",
        )
        completed = []
        for m in ("all", "coi"):
            rec = r[m]
            if raw:
                wd = raw / key
                text = (wd / "original.smv").read_text()
                require(
                    sha(single(text)[0].encode()) == r["single"]
                    and verify(old, wd, m, True, None) == rec,
                    "raw",
                )
            tally[m + "_" + rec["status"]] += 1
            if rec["status"] == "ok":
                require(
                    rec["answers"] == [panel[key]["expected"][1]]
                    and not rec["timeout"]
                    and rec["exit"] == 0,
                    "answer",
                )
                if old[m]["status"] == "ok":
                    require(old[m]["answers"][1:2] == rec["answers"], "confirmation")
                    tally[m + "_confirmed"] += 1
                else:
                    tally[m + "_additional"] += 1
                completed.append(m)
            else:
                require(rec["answers"] is None, "failed trial")
        tally["both"] += len(completed) == 2
        tally["any"] += bool(completed)
        tally["new_any"] += bool(completed) and all(
            old[m]["status"] != "ok" for m in ["all", "coi"]
        )

        def cell(m, r=r):
            t = r[m]
            return (
                "" if t["status"] == "ok" else t["status"] + " "
            ) + f"{t['ms'] / 1000:.2f} ({t['rss'] / 2**20:.1f})"

        print("|" + key + "|" + cell("all") + "|" + cell("coi") + "|")
    return tally


def compare_prior(prior, current):
    require(prior.keys() == current.keys(), "replay population")
    diffs = []
    for k, old in prior.items():
        for field in ("original", "single"):
            require(old[field] == current[k][field], "changed question")
        for mode in ("all", "coi"):
            a, b = old[mode], current[k][mode]
            if (a["status"], a["answers"]) != (b["status"], b["answers"]):
                diffs.append((k, mode, a["status"], b["status"]))
    return diffs


if __name__ == "__main__":
    d = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    rows = read((d or P) / "results.json")
    counts = summarize(rows, d)
    if d:
        if "--record" in sys.argv:
            record(P / "results.json", rows, False)
        print("status or answer changes", compare_prior(read(P / "results.json"), rows))
    print(counts)
