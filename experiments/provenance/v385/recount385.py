"""Reconcile five saved reports without recompiling or opening sample inputs."""

import json
import re
from collections import Counter

from tolerate385 import D, check, need, props


def distinct(pairs):
    row = dict(pairs)
    need(len(row) == len(pairs), "duplicate key")
    return row


def load(name):
    return json.loads((D / name).read_bytes(), object_pairs_hook=distinct)


def synthetic(before, after):
    accepted = []
    for data, revised in ((before, False), (after, True)):
        # Regenerate the input/expectation pin and check each verdict.
        check(data, revised)
        rows = {}
        for key, row in data["rows"].items():
            if "rejection" in row:
                need(set(row) == {"rejection"}, "ambiguous rejection")
                continue
            need(row["jobs"] == row["objects"] == 2 and row["sites"] == [2], "scope")
            need(
                row["status"].keys() == props().keys()
                and all(
                    type(v) is bool for v in [*row["status"].values(), *row["receipt"]]
                ),
                "answers",
            )
            for field in ("model", "map", "probe", "log", "status_log"):
                need(re.fullmatch("[0-9a-f]{64}", row[field]), field)
            rows[key] = row
        accepted.append(rows)
    old, new = accepted
    need(
        len(old) == 18 and len(new) == 36 and all(new[k] == v for k, v in old.items()),
        "retained responses",
    )
    counts = Counter(k for v in new.values() for k, b in v["status"].items() if b)
    need(
        counts["restored"] == sum(v["receipt"][0] for v in new.values()),
        "receipt cross-check",
    )
    print(
        "newly accepted",
        len(new) - len(old),
        "distinct SMV",
        len({v["model"] for v in new.values()}),
    )
    print("reachable", dict(counts))


def first(lane):
    return {
        k.removeprefix("first "): v for k, v in lane.items() if k.startswith("first ")
    }


def nested(group):
    return {k: v for k, v in group.items() if k.startswith("nested")}


def main():
    before, after = load("before.json"), load("after.json")
    totals, coverage, isolate = (
        load("totals.json"),
        load("coverage.json"),
        load("isolate.json"),
    )
    prior = load("../v374/totals.json")
    old = load("../v384/results.json")
    separate = load("../v384/isolated.json")
    need(before["bin"] == totals["previous"] == old["compiler"], "baseline")
    need(
        after["bin"] == totals["current"] == coverage["compiler"] != before["bin"],
        "candidate",
    )
    need(
        len({r["solver"] for r in [before, after, totals, coverage, prior, old]}) == 1,
        "solver",
    )
    synthetic(before, after)
    need(
        totals == {**prior, "previous": before["bin"], "current": after["bin"]},
        "ordinary sample",
    )
    print(
        "ordinary",
        totals["total"]["translation"],
        totals["details"]["change"],
        totals["details"]["sites-artifact"],
    )
    for field in ("inventory", "previous_to_augmented"):
        need(old[field] == coverage[field], field)
    need(
        separate["totals"] == isolate["totals"] and isolate["totals"]["roots"] == 7,
        "isolated roots",
    )
    for report, single in ((old, separate), (coverage, isolate)):
        arms = report["arms"]
        reasons = Counter()
        for family in ("workspace", "nested"):
            lane = arms["augmented " + family]
            need(lane == arms["route_only " + family], "route")
            need(
                lane["roots"] == lane["rejected roots"] == sum(first(lane).values()),
                "rejections",
            )
            need(
                lane["positions"]
                == lane["rejected positions"]
                == sum(
                    v for k, v in lane.items() if k.startswith("positions with first ")
                ),
                "sites",
            )
            reasons.update(first(lane))
            for arm in ("none", "previous"):
                need(
                    arms[arm + " " + family] == old["arms"][arm + " " + family],
                    "unaltered controls",
                )
        seen = Counter()
        for k, v in single["first_diagnosis"].items():
            seen[k.split(" / ")[-1]] += v
        need(seen == reasons and sum(seen.values()) == 7, "isolated vs combined")
        print("first rejection by root", dict(reasons))
    for group in ("arguments", "definitions", "first_diagnosis"):
        need(nested(separate[group]) == nested(isolate[group]), group)
    need(
        coverage["arms"]["augmented nested"] == old["arms"]["augmented nested"],
        "nesting",
    )
    for report, fixed in [
        (separate, {"step structure": 2}),
        (isolate, {"input value": 1, "caller restriction": 1}),
    ]:
        tags = {
            k.removeprefix("workspace target "): v["fixed boolean"]
            for k, v in report["definitions"].items()
            if v.get("fixed boolean")
        }
        need(tags == fixed, "fixed Boolean group")
        print("workspace with fixed tolerance", tags)
    print(
        "calls in input-value group",
        isolate["arguments"]["workspace target input value"],
    )


if __name__ == "__main__":
    main()
