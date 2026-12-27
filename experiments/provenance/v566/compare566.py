"""Score registered YAML contrasts. Alert sets do not have a boundary truth label."""

import json
import sys
from collections import Counter
from pathlib import Path

from scan566 import D, V, cases, cohort, ensure, key, sha, validate
from score539 import stats


def read(path):
    return json.loads(path.read_bytes())


def encode(v):
    return (json.dumps(v, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def replay(folder):
    source = read(folder / "normal/measure.json")
    ensure(encode(source) == encode(read(folder / "measured/measure.json")), "replay")
    normal, timed = [read(folder / k / "timings.json") for k in ["normal", "measured"]]
    old = read(V / "v539/measure.json")
    ensure(
        encode(source) == encode({**old, "compiler": source["compiler"]}),
        "solver and answers",
    )
    ensure(normal.keys() == timed.keys() == old["rows"].keys(), "timing roster")
    times = {}
    for label in normal:
        series = timed[label]["solver"]
        ensure(
            len(series) == 3
            and all(
                v["exit"] == 0 and type(v["bytes"]) is int and v["bytes"] > 0
                for v in series
            ),
            "resource coverage",
        )
        times[label] = {
            "compile_ms": normal[label]["compile_ms"],
            "verify_ms": normal[label]["verify_ms"],
            "max_solver_bytes": max(v["bytes"] for v in series),
        }
    return {
        "replay": sha(encode(source)),
        "compiler": source["compiler"],
        "solver": source["solver"],
        "times": times,
    }


def summary(static, metrics):
    old = read(V / "v539/measure.json")
    expected = validate()
    ensure(
        sha(encode({**old, "compiler": metrics["compiler"]})) == metrics["replay"]
        and metrics["solver"] == old["solver"],
        "reference",
    )
    for k, r in old["rows"].items():
        ensure(
            encode(r["reach"]) == encode(expected[k]["expected"])
            and len(r["reach"]) == 11,
            k,
        )
    times = metrics["times"]
    ensure(times.keys() == expected.keys(), "speed")
    out = {
        k: stats([t[k] for t in times.values()])
        for k in ["compile_ms", "verify_ms", "max_solver_bytes"]
    }
    trace = cohort()
    ensure(
        static["inputs"].keys() == static["records"].keys() == trace.keys(),
        "same population",
    )
    prev = read(V / "v539/static.json")
    for f in ["codeql", "pack", "image", "zizmor", "rules"]:
        ensure(prev[f] == static[f], f)
    ensure(
        len(prev["records"]) == 16
        and all(
            static["records"][k]["alerts"] == v["alerts"]
            for k, v in prev["records"].items()
        ),
        "replication of alerts",
    )
    groups = Counter()
    alerts = Counter()
    rules = Counter()
    changes = {}
    lines = [
        "yaml_pair\texpected_R\tmodel_R\texpected_B_fork\tmodel_B_fork\tmodel_B_same\tcodeql_default\tcodeql_broad\tzizmor"
    ]
    methods = ["default", "broad", "zizmor"]
    for spec in cases():
        if not spec[-1]:
            continue
        name = key(*spec)
        hashes = {n: sha(data) for n, data in trace[name].items()}
        ensure(
            static["inputs"][name]["hashes"] == hashes
            and expected[name]["sha"]
            == {**hashes, "settings.json": expected[name]["sha"]["settings.json"]},
            "bindings",
        )
        same = old["rows"][key(*spec[:-1], False)]["reach"]
        ext = old["rows"][name]["reach"]
        e = expected[name]["expected"]
        ensure(ext["restored"] == same["restored"] and not same["boundary"], "paired")
        groups[f"R{int(ext['restored'])}B{int(ext['boundary'])}"] += 1
        a = static["records"][name]["alerts"]
        ensure(set(a) == set(methods), "profiles")
        for mode in methods:
            alerts[mode] += int(bool(a[mode]))
            rules.update(f"{mode}/{x[0]}" for x in a[mode])
        vals = [
            e["restored"],
            ext["restored"],
            e["boundary"],
            ext["boundary"],
            same["boundary"],
            *[len(a[m]) for m in methods],
        ]
        lines.append("\t".join([name, *[str(int(x)) for x in vals]]))
        for i, axis in [(2, "skip"), (3, "deny"), (4, "read")]:
            if not spec[i]:
                continue
            alternate = list(spec)
            alternate[i] = False
            k = key(*alternate)
            diff = {j for j, v in trace[name].items() if trace[k][j] != v}
            ensure(diff == {"reader.yml"}, "paired inputs")
            w = static["records"][k]["alerts"]
            alt = old["rows"][k]["reach"]
            counts = changes.setdefault(axis, Counter())
            counts["pairs"] += 1
            counts["boundary_difference"] += int(ext["boundary"] != alt["boundary"])
            counts["receipt_difference"] += int(ext["restored"] != alt["restored"])
            for m in methods:
                counts[m + "_difference"] += int(a[m] != w[m])
    ensure(
        sum(groups.values()) == 192 and all(c["pairs"] == 96 for c in changes.values()),
        "denominators",
    )
    out.update(classes=groups, alerted=alerts, findings=rules, changes=changes)
    return out, ("\n".join(lines) + "\n").encode()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        c, scan = map(Path, sys.argv[1:])
        metrics = replay(c)
        static = read(scan / "results.json")
    else:
        metrics = read(D / "metrics.json")
        static = read(D / "static.json")
    a, t = summary(static, metrics)
    for f, v in [
        ("comparison.tsv", t),
        ("summary.json", encode(a)),
        ("metrics.json", encode(metrics)),
        ("static.json", encode(static)),
    ]:
        if len(sys.argv) > 1:
            target = c / f
            if not target.exists():
                target.write_bytes(v)
            ensure(target.read_bytes() == v, "local " + f)
        else:
            ensure((D / f).read_bytes() == v, f)
    print(a)
