"""Validate matched endpoints and export per-profile timings without merging timeouts."""

import math
import sys
from statistics import mean

from scale540 import D, V, cohort, ensure, fixture, read, sha


def check(doc):
    baseline = read(V / "v539/measure.json")
    ensure(all(doc[k] == baseline[k] for k in ("compiler", "solver")), "versions")
    rows = doc["rows"]
    ensure(set(rows) == set(dict(cohort())), "population")
    lines = [
        "n\tneeds\tpermission\tvariables\tcompile_mean_ms\tverify1_ms\tverify2_ms\tverify_mean_ms\tpeak_solver_mib\tboundary"
    ]
    for k, args in cohort():
        runs = rows[k]
        n, style, write = args
        ensure(len(runs) == 3, k)
        expected = {name: sha(data) for name, data in fixture(*args).items()}
        for r in runs:
            ensure(r["inputs"] == expected, k)
            ensure(
                r["status"] == "completed-with-unknown-coverage"
                and all(type(v) is bool for v in r["reach"].values())
                and r["reach"] == {"all": True, "missing": False, "boundary": write},
                k,
            )
            ensure(
                all(
                    type(r.get(n)) in (float, int) and math.isfinite(r[n]) and r[n] > 0
                    for n in ("compile_ms", "ms")
                ),
                k,
            )
            ensure(
                all(
                    r[c] == runs[0][c]
                    for c in ("model", "probe", "diagnostics", "variables")
                ),
                k,
            )
        measure = runs[-1]["solver"]
        ensure(
            len(measure) == 3
            and all(
                type(q["exit"]) is int
                and q["exit"] == 0
                and type(q["bytes"]) is int
                and q["bytes"] > 0
                for q in measure
            ),
            k,
        )
        lines.append(
            "\t".join(
                map(
                    str,
                    [
                        n,
                        style,
                        "write" if write else "read",
                        runs[0]["variables"],
                        round(mean(r["compile_ms"] for r in runs[:2]), 3),
                        runs[0]["ms"],
                        runs[1]["ms"],
                        round(mean(r["ms"] for r in runs[:2]), 3),
                        round(max(s["bytes"] for s in measure) / 1048576, 2),
                        int(write),
                    ],
                )
            )
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    data = read(D / "scale.json")
    table = check(data)
    if sys.argv[1:] == ["--table"]:
        print(table, end="")
    else:
        ensure(table == (D / "timing.tsv").read_text(), "summary")
        print("18 configurations, 54 runs, 3 predicates each")
