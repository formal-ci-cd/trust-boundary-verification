"""A second count from measured bits and literal input differences."""

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

from compare203 import PIN, V, digest, need, read, series, summarize, truth


def validate(data):
    need(
        set(data["signatures"]) == set(data["signature_by_pair"].values()),
        "unused class",
    )
    for code, alerts in data["signatures"].items():
        need(
            code == digest(json.dumps(alerts, sort_keys=True).encode())[:16],
            "signature",
        )
        need(alerts.keys() == {"default", "broad", "zizmor"}, "suite")
    need(
        data["zizmor"] == read((V / "v185/results.json").read_bytes())["zizmor"],
        "zizmor",
    )
    need(
        {k for k, v in data["v186"].items() if v is None} == {"v186-04"}, "unknown case"
    )
    need(all(v is None or type(v) is bool for v in data["v186"].values()), "type")


def count(data, actual):
    validate(data)
    statements = truth()
    lines = {
        k: f["source.yml"].splitlines() + f["reader.yml"].splitlines()
        for k, f in series()
    }
    for n in [3, 4]:
        subset = {k: v for k, v in statements.items() if k.index("-") == n - 1}
        args = {k: [*k.split("-")[0], *k.split("-")[1:]] for k in subset}
        a = Counter()
        expected = []
        for x, y in combinations(sorted(subset), 2):
            if sum(i != j for i, j in zip(args[x], args[y], strict=True)) != 1:
                continue
            if sum(i != j for i, j in zip(lines[x], lines[y], strict=True)) != 1:
                continue
            a["pairs"] += 1
            if x in data["failed"] or y in data["failed"]:
                a["unknown"] += 1
                continue
            a["scored"] += 1
            sig = lambda k: data["signatures"][data["signature_by_pair"][k]]
            same = sig(x) == sig(y)
            a["alerts"] += not same
            left, right = subset[x], subset[y]
            hit = lambda r, n=n: {i for i in range(n) if r["get" + str(i)]}
            a["p2"] += bool(hit(left)) != bool(hit(right))
            a["p2_same_alerts"] += same and bool(hit(left)) != bool(hit(right))
            a["generation_same_alerts"] += same and hit(left) != hit(right)
            differing = {k for k, v in left.items() if v != right[k]}
            if same and differing and all(k.startswith("pair") for k in differing):
                need(
                    all(
                        left["at" + label[4:]] and right["at" + label[4:]]
                        for label in differing
                    ),
                    "missing checkpoint",
                )
                expected.append([x, y])
        observed = actual[str(n)]["metrics"]["one_line"]
        need(all(observed.get(k, 0) == v for k, v in a.items()), "line recount")
        need(
            sorted(actual[str(n)]["branch_only_one_line"]) == expected,
            "branch contrast",
        )
        print(n, a["pairs"], a["scored"], len(expected))


def tests():
    alerts = {x: [] for x in ["zizmor", "broad", "default"]}
    key = digest(json.dumps(alerts, sort_keys=True).encode())[:16]
    ids = {k: key for k, _ in series()}
    small = {k: k != "v186-04" for k in ids if k.startswith("v186-")}
    small["v186-04"] = None
    data = {
        "registry": PIN,
        "v186": small,
        "signatures": {key: alerts},
        "signature_by_pair": ids,
        "failed": {},
        "zizmor": read((V / "v185/results.json").read_bytes())["zizmor"],
    }
    missing = "AA-all-0"
    ids.pop(missing)
    data["failed"][missing] = "missing"
    result = summarize(data)
    need(
        result["3"]["metrics"]["all"]["unknown"] == 13, "missing input not quarantined"
    )
    count(data, result)
    for change in ["unknown", "modified", "unregistered", "missing"]:
        bad = json.loads(json.dumps(data))
        if change == "unknown":
            bad["v186"]["v186-04"] = False
        if change == "modified":
            bad["signatures"][key]["zizmor"].append(["fake", []])
        if change == "unregistered":
            bad["signature_by_pair"][missing] = key
        if change == "missing":
            bad["signature_by_pair"].pop("CC-all-0")
        try:
            validate(bad)
            summarize(bad)
        except ValueError:
            continue
        raise ValueError(change)
    print("four altered copies rejected")


if __name__ == "__main__":
    if "--test" in sys.argv:
        tests()
    else:
        base = Path(__file__).parent
        count(
            read((base / "signatures.json").read_bytes()),
            read((base / "results.json").read_bytes()),
        )
