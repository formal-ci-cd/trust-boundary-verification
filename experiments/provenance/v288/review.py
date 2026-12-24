"""Recount archived tables without a solver. Distinguish cross-checks from raw replay."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]


def need(condition, msg):
    if not condition:
        raise ValueError(msg)


def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs), "duplicate field")
    return d


def load(key):
    return json.loads((V / (key + ".json")).read_bytes(), object_pairs_hook=unique)


def checkpoints():
    rows = load("v281/results")["rows"]
    need(len(rows) == 8, "replay coverage")
    for k, x in rows.items():
        a, b, c = x["keep"], x["replace"], x["early"]
        need(
            a["state"] == b["state"] != c["state"]
            and a["prefix"] == b["prefix"] != c["prefix"]
            and a["initial"] == b["initial"] == c["initial"],
            k,
        )
        need([t["third_received"] for t in [a, b, c]] == [k[2] == "R", False, True], k)
        need(
            len(x["ctl"]) == 14
            and (x["ctl"][6], x["ctl"][13]) == (str(int(k[2] == "R")), "1"),
            k,
        )


def panel():
    old = load("v282/comparison")
    notes = load("v282/traces")
    for v in ["before", "after"]:
        summary, stages = old["versions"][v]
        need(not summary["mismatch"] and not summary["unknown"], v)
        need(
            stages["stages"]
            == {"0000": 128, "1000": 161, "1100": 98, "1110": 172, "1111": 238}
            and stages["controls"] == 128
            and stages["changes"] == 0,
            v,
        )
    groups = old["groups"].values()
    need(
        not old["changes"] and sum(v["matching_answers"] for v in groups) == 5944,
        "paired",
    )
    need(
        sum(v.get("trace_pairs", 0) for v in groups) == 1567
        and sum(v.get("changed_trace_summaries", 0) for v in groups) == len(notes),
        "witnesses",
    )
    need(len({(r[0], r[1]) for r in notes}) == len(notes), "repeated comparison")
    changes = Counter()
    for _, _, kind, l, r in notes:
        need(l != r, "unchanged witness")
        sender = l[1] != r[1]
        receiver = l[0].rsplit("_", 1)[0] != r[0].rsplit("_", 1)[0]
        need(
            kind
            == (
                "both"
                if sender and receiver
                else "sender"
                if sender
                else "receiver"
                if receiver
                else "position"
            ),
            kind,
        )
        changes[kind] += 1
    need(
        changes == {"both": 1, "sender": 11, "receiver": 3, "position": 57},
        "witness types",
    )


def coverage(d, g):
    a = d["strata"]
    fields = [
        "n",
        "flat",
        "complete",
        "partial",
        "missing",
        "rejected",
        "gaps",
        "complete_with_gaps",
    ]
    for k, v in a.items():
        need(
            v["n"] == v["flat"] + v.get("rejected", 0)
            and v["flat"]
            == sum(v.get(t, 0) for t in ["complete", "partial", "missing"]),
            k,
        )
    for group in ["roles/", "artifact/", "usage/", "cache/"]:
        tag = "cache" if group == "cache/" else "artifact"
        for f in fields:
            need(
                sum(r.get(f, 0) for k, r in a.items() if k.startswith(group))
                == a[tag].get(f, 0),
                (group, f),
            )
    need(
        [a["artifact"][k] for k in fields] == [272, 255, 214, 9, 32, 17, 23, 19],
        "artifact roster",
    )
    need(a["artifact"]["n"] + a["cache"]["n"] - a["usage/mixed"]["n"] == 396, "union")
    totals = Counter()
    operations = Counter()
    for k, r in d["positions"].items():
        if k.startswith("artifact/"):
            totals.update(r)
            need(r.get("missing", 0) == g["layers"][k.split("/")[1]], k)
        if k in ["upload-artifact", "download-artifact", "upload-artifact/merge"]:
            operations.update(r)
    need(
        totals == operations == {"all": 665, "missing": 77, "rejected": 83}, "positions"
    )
    gap = Counter()
    for k, v in g["reasons"].items():
        gap[k.split("/")[-1]] += v
    need(gap == {"no_step": 31, "no_operation": 45, "no_object": 1}, "stages")
    need(
        sum(g["diagnostics"].values()) == 46
        and sum(g["no_step_alternative"].values()) == 31,
        "diagnostic counts",
    )
    need(
        sum(g["versions"].values())
        == sum(v for k, v in g["diagnostics"].items() if k.endswith("/action-contract"))
        == 21,
        "references",
    )


def times():
    for n, counts in [(276, (18, 26)), (286, (17, 20))]:
        rows = load(f"v{n}/results")["rows"]
        for mode, count in zip(("dynamic", "grouped"), counts, strict=True):
            attempts = [x[mode] for x in rows.values()]
            need(
                len(attempts) == 26 and all(t["limit"] >= 14400 for t in attempts),
                "4-hour window",
            )
            need(
                sum("answers" in t and t["elapsed_ms"] <= 14400000 for t in attempts)
                == count,
                "completed",
            )
    control = load("v276/results")["rows"]
    states = load("v289/summary")
    need(set(states) == set(control), "state inventory")
    timeouts = {k for k, v in control.items() if "unknown" in v["dynamic"]}
    need(
        len(timeouts) == 8
        and all(control[k]["dynamic"]["unknown"] == "timeout" for k in timeouts),
        "selection",
    )


def main():
    scripts = [
        "v268/recount268",
        "v269/quantify",
        "v271/recount271",
        "v273/compare273",
        "v275/recount275",
        "v277/check277",
        "v279/explicit",
        "v280/recount280",
        "v283/recount283",
        "v287/disjoint287",
    ]
    if "--timings" in sys.argv:
        scripts.extend(
            ["v286/recount286", "v289/recount289", "v292/compare292", "v293/pair293"]
        )
        times()
    for s in scripts:
        subprocess.run(
            [sys.executable, "-B", V / (s + ".py")],
            cwd=V.parents[1],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        print(s, "OK", flush=True)
    checkpoints()
    panel()
    coverage(load("v284/summary"), load("v285/summary"))
    print("v281, v282, v284, v285 saved summaries cross-checked")


if __name__ == "__main__":
    main()
