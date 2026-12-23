"""Reconcile the original, split, extended and grouped CTL series by input."""

import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v213"), str(V / "v212")]
from measure212 import read, require
from wider import larger


def load(n, stem="results"):
    return read(V / f"v{n}" / (stem + ".json"))


def panel():
    keys = {k: r["expected"] for k, r in larger().items() if r["args"][0] >= 24}
    require(len(keys) == 6, "control family")
    base = load(213, "rows")
    old = load(216, "timings")
    single = load(227)
    previous = load(219)
    timed = load(220)
    result = {}
    for n in [222, 231, 240]:
        plan = load(n, "plan")
        tests = load(n)
        require(
            plan.keys() == tests.keys()
            and len(tests) == {222: 32, 231: 24, 240: 12}[n],
            "inventory",
        )
        for name, r in tests.items():
            p = plan[name]
            require(
                [p[x] for x in ("answers", "mode", "retry", "source", "text")]
                == [r[x] for x in ("expected", "mode", "retry", "original", "probe")],
                name,
            )
            require(r.get("forward", False) == (n == 240), "forward")
            require(
                len(p["tags"]) == 1 + len(r["expected"]) and p["tags"][0] == "FALSE",
                "initial",
            )
        result[n] = tests
    require(
        load(240, "plan")
        == {k: r for k, r in load(231, "plan").items() if r["mode"] == "coi"},
        "identical probes",
    )
    result[242] = load(242)
    require(result[242].keys() == keys.keys(), "order population")
    buckets = defaultdict(Counter)
    ratios = defaultdict(list)

    def add(group, r, expected, limit, extra=0):
        c = buckets[group]
        c["attempts"] += 1
        if r["status"] == "ok":
            require(
                r["answers"] == expected
                and all(type(x) is bool for x in r["answers"])
                and not r.get("timeout", False)
                and r["exit"] == 0,
                "finished",
            )
            c["answered"] += 1
            c["answers"] += len(expected)
            c["within_900"] += r["ms"] <= 900000
            c["with_gate_900"] += r["ms"] + extra <= 900000
            c["within_10800"] += r["ms"] <= 10800000
        else:
            require(
                r["exit"] == -9
                and r.get("timeout", True)
                and r["status"] == "timeout"
                and r["answers"] is None
                and r["ms"] >= limit * 1000,
                "abstain",
            )
            c["timeout"] += 1

    for k, ref in keys.items():
        raw = base[k]["probes"]["queries"]
        static = result[242][k]
        require(
            static["probe"] == raw
            and all(
                static[t] == old[k][t] for t in ("probe", "bits", "old", "order_hash")
            ),
            "identical order",
        )
        for mode in ("all", "coi"):
            name = k + "-" + mode
            retry = result[222][name]
            require(
                base[k][mode]["status"] == "timeout"
                and retry["probe"] == raw
                and retry["retry"],
                "same case",
            )
            add("222-batch-" + mode, retry, ref, 21600)
            o = result[231][name + "-original"]
            q = result[231][name + "-reduced"]
            require(
                o["probe"] == raw and q["original"] == raw and q["probe"] != raw, "body"
            )
            require(single[k]["guard"]["proved"], "proof")
            for i in range(5, 9):
                require(
                    single[k]["answers"][str(i)]["answers"] == [ref[i - 1]],
                    "individual",
                )
            add("231-" + mode + "-original", o, ref, 18000)
            add("231-" + mode + "-reduced", q, ref, 18000, load(231, "gates-ms")[k])
            if o["answers"] is not None and q["answers"] is not None:
                ratios["231-" + mode].append(o["ms"] / q["ms"])
            if mode == "coi":
                for t in ("original", "reduced"):
                    f = result[240][name + "-" + t]
                    add("240-" + t, f, ref, 10800)
                complete = result[240][name + "-original"]
                ratios["240-vs-242-coi"].append(complete["ms"] / static[mode]["ms"])
            add("242-" + mode, static[mode], ref, 10800)
        if not k.startswith("31-"):
            continue
        for i in [2, 5, 6, 7, 8]:
            label = k + "-q" + str(i)
            r = result[222][label]
            digest = (
                previous[k]["single"] if i == 2 else timed[k + "-" + str(i)]["single"]
            )
            require(
                r["probe"] == digest and r["retry"] and r["original"] == raw,
                "same single",
            )
            add("222-individual", r, [ref[i - 1]], 21600)
        for t in ("end", "yes", "no", "from_c", "finish"):
            r = result[222][k + "-" + t]
            require(not r["retry"] and r["original"] == raw, "control")
            add("223", r, [ref[1] if t in ("yes", "from_c") else True], 21600)
    require(sum(c["attempts"] for c in buckets.values()) == 80, "all rows")
    return dict(buckets), dict(ratios)


if __name__ == "__main__":
    counts, ratios = panel()
    for group, c in sorted(counts.items()):
        print(group, dict(c))
    for g, r in ratios.items():
        print(g, [round(x, 3) for x in r], "median", round(median(r), 3))
