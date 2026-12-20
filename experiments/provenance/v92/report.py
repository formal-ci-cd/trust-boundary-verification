from joint import read, digest, emit, require, entries, packed, SYMBOLS
from collections import Counter, defaultdict
from pathlib import Path
import sys


def main(d):
    require(
        digest(d / "plan.json")
        == "3abdba36089c219219ce191128b5b59ef24258b0c4cb61ef4216c8d861eebc7a",
        "plan",
    )
    rows = read(d / "grid/rows.json")
    plan = read(d / "plan.json")
    require(
        {k: packed(f, e, x) for k, f, e, x in entries()} == plan
        and rows.keys() == plan.keys(),
        "keys",
    )
    groups = defaultdict(Counter)
    for k, r in rows.items():
        g = groups[k[0]]
        g["inputs"] += 1
        require(r["expected"] == plan[k]["answers"], "reference")
        for i, q in enumerate(["aggregate", *SYMBOLS]):
            g[q] += r["ctl"][i] == "reach"
            g["ctl_unknown"] += r["ctl"][i] == "unknown"
            if i:
                for method in ("sat", "bdd"):
                    g[method + "_unknown"] += r[q][method]["answer"] == "unknown"
        g["matches"] += r["match"]
    emit(
        d / "summary.json",
        dict(
            binary="7fab76c98c0ad96a4b7bd6cc794c2f7cbf25623373cd473cd46c3538ac6d5e5c",
            plan=digest(d / "plan.json"),
            rows=digest(d / "grid/rows.json"),
            series={"v79": groups["c"], "v88": groups["u"], "v89": groups["x"]},
        ),
    )
    print(groups)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
