from predict import read, emit, require, digest, design99
from collections import Counter, defaultdict
from pathlib import Path
import sys


def main(d):
    plan = {k: r for k, (f, r) in design99()}
    require(
        plan == read(d / "plan.json")
        and digest(d / "plan.json")
        == "8055d307ad85c28e607c4105f47f33e6480f8af1882462664aaa5830d04f5760",
        "plan",
    )
    data = {m: read(d / m / "rows.json") for m in ["models", "combined", "bdd", "coi"]}
    require(all(x.keys() == plan.keys() for x in data.values()), "coverage")
    g = defaultdict(Counter)
    matched = defaultdict(set)
    for k, v in plan.items():
        r = data["combined"][k]
        b = data["bdd"][k]
        c = data["coi"][k]
        ref = v["expected"]
        require(
            c["answer"] == ref and r["answer"] == b["answer"] == ref["scoped"],
            "mismatch",
        )
        if r["method"] == "replay":
            require(r["aux"]["hit"] and r["aux"]["valid"], "proof")
        if r["method"] == "lemma":
            require(r["aux"]["proof"]["proved"], "proof")
        for n in ["all", str(v["sizes"])]:
            z = g[n]
            z["cases"] += 1
            z["direct_" + r["direct"]["answer"]] += 1
            z["external"] += c["answer"]["external"] == "reach"
            z["joint_" + r["answer"]] += 1
            z["method_" + r["method"]] += 1
            z["matches"] += 1
        j = v["index"]
        matched[(*v["sizes"], j, v["store"][j], v["take"][j])].add(r["answer"])
    require(
        len(matched) == 24 and all(len(v) == 1 for v in matched.values()), "other job"
    )
    emit(
        d / "summary.json",
        dict(
            rows={m: digest(d / m / "rows.json") for m in data},
            groups=g,
            sets=len(matched),
            max_bdd_s=round(max(r["ms"] for r in data["bdd"].values()) / 1000, 3),
        ),
    )
    print(g["all"])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
