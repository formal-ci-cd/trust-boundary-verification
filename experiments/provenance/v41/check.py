"""Reconcile the public v40/v41 tables without using the local workflow corpus."""

import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def check(ok, label):
    if not ok:
        raise ValueError(label)


def read(name):
    return json.loads((HERE / name).read_text())


def margins(rows):
    left, right = Counter(), Counter()
    for change, n in rows.items():
        check(type(n) is int and n > 0, change)
        a, b = change.split(" -> ")
        left[a] += n
        right[b] += n
    return left, right


def scope(summary):
    counts = Counter()
    for label, n in summary["cross"].items():
        counts[label.split("/")[1]] += n
    return counts


def verify():
    delta = read("delta.json")
    report = read("summary.json")
    new = report["total"]
    old = read("../v40/summary.json")["total"]
    pair = [old, new]
    for label, get in {
        "roles": lambda r: r["all"]["grades"],
        "groups": lambda r: r["groups"],
        "setup": lambda r: r["setup_requested"]["grades"],
        "scope": scope,
        "first_error": lambda r: {
            "accepted": r["compiled"],
            **{k: v["inputs"] for k, v in r["rejections"].items()},
        },
    }.items():
        check(margins(delta[label]) == tuple(map(get, pair)), label)
    for field in ("groups", "cross", "failure_reasons", "dependencies"):
        check(
            Counter(report["dev"][field]) + Counter(report["confirm"][field])
            == new[field],
            field,
        )
    for group in ["dev", "confirm", "total"]:
        r = report[group]
        grades = Counter()
        for action, counts in r["actions"].items():
            if action.startswith("setup-"):
                continue
            grades.update(counts["grades"])
        check(grades == r["all"]["grades"], "action positions")
        check(sum(grades.values()) == r["all"]["steps"], "all positions")
        check(
            sum(r["failure_reasons"].values())
            == r["gap"]["steps"]
            == grades["partial"] + grades["none"],
            "gap",
        )
        check(
            r["groups"]["mixed"] + r["groups"]["missing"] == r["gap"]["files"],
            "incomplete inputs",
        )
    check(sum(delta["input_rows"].values()) == new["inputs"] == 1000, "rows")
    check(delta["roles"]["all -> all"] == old["all"]["grades"]["all"], "retained")
    check(sum(delta["changed_sites"].values()) == 17, "changes")
    check(
        sum(delta["supported_unbound"].values()) == delta["setup"]["other -> unbound"],
        "setup-node",
    )
    for summary, values in zip(
        pair, margins(delta["candidate_transitions"]), strict=True
    ):
        values.pop("outside", None)
        counts = Counter()
        for key, n in values.items():
            group, material = key.split("/")
            check(material in ("none", "named", "region"), "material")
            counts[group + "/candidate"] += n
        check(
            counts
            == {k: n for k, n in summary["cross"].items() if k.endswith("/candidate")},
            "candidate groups",
        )
        check(values["complete/named"] == 6, "joint coverage")
    check(
        values
        == {
            "complete/named": 6,
            "complete/region": 21,
            "complete/none": 50,
            "mixed/named": 1,
            "mixed/region": 7,
            "mixed/none": 8,
        },
        "joint table",
    )
    check(
        delta["candidate_transitions"].get("mixed/none -> mixed/named") == 1
        and delta["candidate_transitions"].get("outside -> complete/none") == 1,
        "distinct improvements",
    )
    before = read("../v40/controls.json")["cases"]
    after = read("controls.json")["cases"]
    check(set(before) == set(after) and len(after) == 40, "path cases")
    check(
        all(
            v["role"] == "all" and v["paths"] == ["/workspace/store"]
            for v in after.values()
        ),
        "location",
    )
    check(
        Counter(before[k]["role"] + " -> " + after[k]["role"] for k in after)
        == delta["mini"],
        "controls",
    )
    l2 = read("l2.json")
    check(
        l2["results"] == {"independent": 12, "indirect": 3, "absent": 84}
        and not l2["differences"],
        "l2",
    )
    check(
        sum(l2["results"].values()) == l2["sources"] == 99
        and l2["models"] == 2 * l2["sources"]
        and l2["queries_per_method"] == 4 * l2["models"],
        "query counts",
    )
    print("OK: 1000 inputs, 1028 positions, 40 path controls, 99 L2 cases")
    print("Candidate input transitions:", delta["candidate_transitions"])


if __name__ == "__main__":
    verify()
