"""Account for the prior run, time extension and follow-up proofs separately."""

from joint97 import read, require, digest, emit, create
from pathlib import Path
from collections import Counter, defaultdict
import sys


def main(s, d):
    plan = {k: r for k, (f, r) in create()}
    require(
        plan == read(s / "plan.json")
        and digest(s / "plan.json")
        == "a56dd64f622c4b82289b7ed6d85af85a8f85227e4e2c14da317f5c9cab6ba9ff",
        "plan",
    )
    rows = {m: read(s / m / "rows.json") for m in ("sat", "bdd", "coi", "extended")}
    added = read(d / "grid/rows.json")
    require(
        all(
            rows[m].keys() == added.keys() == plan.keys() for m in ("sat", "bdd", "coi")
        ),
        "membership",
    )
    require(
        {k for k, r in rows["bdd"].items() if r["answer"] == "unknown"}
        == set(rows["extended"]),
        "extension",
    )
    groups = defaultdict(Counter)
    for k, p in plan.items():
        expected = p["expected"]["scoped"]
        coi = rows["coi"][k]
        require(
            coi["joint"] == dict(initial="reach", **p["expected"])
            and coi["answer"] == expected,
            "coi",
        )
        b = rows["bdd"][k]
        corrected = rows["extended"].get(k, b)
        direct = rows["sat"][k]["answer"]
        a = added[k]
        require(
            corrected["answer"] == expected
            and direct in (expected, "unknown")
            and b["answer"] in (expected, "unknown"),
            "answers",
        )
        require(not (a["hit"] and a["proof"]["proved"]), "collision")
        require(not a["hit"] or (a["valid"] and expected == "reach"), "replay")
        require(not a["proof"]["proved"] or expected == "unreachable", "invariant")
        proof = direct
        if direct == "unknown":
            if a["hit"]:
                proof = "reach"
            if a["proof"]["proved"]:
                proof = "unreachable"
        for name in ["all", str(p["n"])]:
            g = groups[name]
            g["n"] += 1
            g["sat_" + direct] += 1
            g["bdd_" + b["answer"]] += 1
            g["after_extension_" + corrected["answer"]] += 1
            g["coi_" + coi["answer"]] += 1
            g["valid_xml"] += a.get("valid", False)
            g["replay_hit"] += a["hit"]
            g["strong_proof"] += a["proof"]["proved"]
            g["supplement_" + proof] += 1
            g["supplement_agree"] += proof == expected
    pins = {m: digest(s / m / "rows.json") for m in rows}
    emit(
        s / "summary.json",
        dict(
            pins=pins,
            extension_seconds={
                k: round(r["ms"] / 1000, 3) for k, r in rows["extended"].items()
            },
            groups=groups,
        ),
    )
    emit(
        d / "summary.json",
        dict(
            prior=pins["sat"], rows=digest(d / "grid/rows.json"), totals=groups["all"]
        ),
    )
    print(groups["all"])


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
