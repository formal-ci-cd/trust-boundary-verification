"""Compare raw rows after the independent runner has exited. No aggregate-only matches."""

from pathlib import Path
from collections import Counter
import sys
from reference import require, dump, json, digest


def read(p):
    return json.loads(p.read_bytes())


def run(root):
    baseline = root / "stage101"
    new = root / "stage118"
    sim = root / "stage119"
    tables = {}
    initial = {}
    for name in ("base", "jobs", "revision"):
        path = baseline / name / "rows.json"
        require(
            digest(path.read_bytes())
            == read(baseline / "summary.json")["hashes"][name],
            "base",
        )
        for k, row in read(path).items():
            require(
                k not in initial and row["agree"] and row["full"] == row["reduced"],
                "initial",
            )
            initial[k] = row["full"]
    for variant in ("original", "present", "absent", "literal", "no_literal"):
        direct = read(sim / (variant + ".json"))
        path = (new / variant / "rows.json") if variant != "original" else None
        res = (
            read(path)
            if path
            else {k: dict(status="match", full=a) for k, a in initial.items()}
        )
        require(res.keys() == direct.keys(), "keys")
        counts = Counter()
        failures = {}
        issues = Counter()
        for k, t in res.items():
            x = direct[k]["stages"]
            counts["conditions"] += 1
            for phase, i in [("origin", 0), ("saved", 1), ("placed", 2), ("write", 3)]:
                counts["local_" + phase] += x[i] == "reach"
            if t["status"] == "not_compiled":
                log = (new / variant / k / "compile.log").read_text().strip()
                issues[log] += 1
                counts["unexpressed"] += 1
                continue
            counts["compiled"] += 1
            y = t["full"]
            if path:
                require(t["fast"]["answer"] == y, "solver mismatch")
                counts["same_inherited"] += y == initial[k]
                counts["matches_plan"] += t["status"] == "match"
                counts["opaque_diagnostic"] += "shell-contract" in t["diagnostics"]
            if "unknown" in y:
                counts["unknown"] += 1
                continue
            counts["local_agreement"] += x == y
            counts["local_difference"] += x != y
            for phase, i in [("origin", 0), ("saved", 1), ("placed", 2), ("write", 3)]:
                counts["model_" + phase] += y[i] == "reach"
                counts[phase + "_model_only"] += y[i] == "reach" and x[i] != "reach"
                counts[phase + "_local_only"] += x[i] == "reach" and y[i] != "reach"
            if x != y:
                failures[k] = dict(model=y, observed=x)
        dump(sim / (variant + "-differences.json"), failures)
        tables[variant] = dict(
            counts=counts,
            rejections=issues,
            local=digest((sim / (variant + ".json")).read_bytes()),
            model=digest(path.read_bytes()) if path else None,
            differences=digest((sim / (variant + "-differences.json")).read_bytes()),
        )
        print(
            variant,
            counts["conditions"],
            counts["local_agreement"],
            counts["local_difference"],
            counts["unexpressed"],
            counts["placed_model_only"],
            counts["placed_local_only"],
            issues,
        )
    dump(sim / "summary.json", tables)
    dump(
        new / "summary.json",
        {
            k: dict(counts=r["counts"], model=r["model"], rejections=r["rejections"])
            for k, r in tables.items()
            if k != "original"
        },
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
