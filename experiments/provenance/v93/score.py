"""Keep decoders and the subsequent proof split as different stages."""

from longpr import read, emit, require, digest, design
from pathlib import Path
from collections import Counter, defaultdict
import sys


def run(d, l):
    expected = {k: r for k, (f, r) in design()}
    phase = {m: read(d / m / "rows.json") for m in ["models", "combined", "bdd"]}
    extra = read(l / "rows.json")
    pins = read(l / "summary.json")
    require(
        digest(d / "plan.json")
        == pins["plan"]
        == "424c724eb5f45fa9a4787d189c8812b3a9451b14936e585bd10eee67c183d8bf"
        and read(d / "plan.json") == expected
        and digest(l / "rows.json") == pins["results"]
        and digest(d / "models/rows.json") == pins["models"],
        "cohort",
    )
    require(
        all(rows.keys() == expected.keys() == extra.keys() for rows in phase.values()),
        "membership",
    )
    stats = defaultdict(Counter)
    for k, r in expected.items():
        c = phase["combined"][k]
        b = phase["bdd"][k]
        x = extra[k]
        a = c["answer"]
        direct = "unknown" if c["reason"] == "inconclusive" else a
        p = x["proves"]
        require(
            b["answer"] == r["expected"]
            and a in (b["answer"], "unknown")
            and (not p or b["answer"] == "unreachable"),
            "agreement",
        )
        if "extra" in c:
            require(
                c["extra"]["valid"]
                and c["extra"]["answer"] == "reach"
                and c["joint"] == (a == "reach"),
                "xml",
            )
        final = "unreachable" if a == "unknown" and p else a
        for group in ("all", r["group"], r["mode"]):
            z = stats[group]
            z["n"] += 1
            z["direct_" + direct] += 1
            z["combined_" + a] += 1
            z["bdd_" + b["answer"]] += 1
            z["supplement_" + final] += 1
            z["replayed"] += "extra" in c
            z["generic_only"] += c.get("joint") is False
            z["agreement"] += final == b["answer"]
    result = dict(
        totals=stats,
        hashes={name: digest(d / name / "rows.json") for name in phase},
        lemma_table=pins["results"],
        max_bdd_seconds=round(max(r["ms"] for r in phase["bdd"].values()) / 1000, 3),
        max_depth=max(
            c.get("extra", {}).get("depth", 0) for c in phase["combined"].values()
        ),
    )
    emit(d / "summary.json", result)
    print(stats["all"])


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
