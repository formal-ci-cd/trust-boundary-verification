"""Partition uncovered Artifact positions and rejected roots without emitting source data."""

import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v285"), str(V / "v270")]
from gaps285 import missing_positions, report
from strata import best, calculate, check, digest, read, target, write


def refusal(msg):
    if "matrix生成Shell" in msg:
        return "matrix-shell"
    if "matrix" in msg:
        return "matrix-other"
    if "外部再利用workflow" in msg:
        return "external-workflow"
    if "jobs mapping" in msg:
        return "jobs"
    return "other"


def aggregate(store, old, base):
    anchor = read(V / "v299/summary.json")
    check(report(store, old) == read(V / "v285/summary.json"), "previous trial")
    raw = calculate(store, base)
    check(
        raw["binary"] == anchor["now"]
        and raw["solver"] == anchor["solver"]
        and raw["strata"]["total"] == anchor["all"],
        "current trial",
    )
    gaps = missing_positions(store, base)
    inputs = read(base / "results.json")
    why = {"all": Counter(), "artifact": Counter()}
    grades = Counter()
    for k, g in read(store / "resolved.json").items():
        ops = [
            e
            for e in g["edges"]
            if target(e) and "artifact" in e["ref"].lower().split("@")[0]
        ]
        arm = best(inputs[k])
        run = inputs[k][arm]
        if run["status"] == "flat":
            grades["expanded"] += len(ops)
            continue
        d = base / k / arm
        log = d / "compile.log"
        trial = read(d / "trial.json")
        check(
            run["status"] == "rejected"
            and trial["exit"] == 1
            and trial["compiler_log"] == digest(log),
            "refusal",
        )
        key = refusal(log.read_text().partition("\n")[0])
        why["all"][key] += 1
        if ops:
            why["artifact"][key] += 1
            grades["rejected"] += len(ops)
    check(sum(why["all"].values()) == anchor["all"]["translation"]["rejected"], "roots")
    check(
        sum(why["artifact"].values()) == anchor["counts"]["artifact"]["rejected"],
        "artifact roots",
    )
    grades["missing"] = sum(gaps["layers"].values())
    grades["mapped"] = grades.pop("expanded") - grades["missing"]
    check(sum(grades.values()) == 825, "positions")
    return {"rejected_inputs": why, "artifact_positions": grades, "missing": gaps}


if __name__ == "__main__":
    data = aggregate(*(Path(p).resolve() for p in sys.argv[1:4]))
    p = Path(sys.argv[4])
    if "--audit" not in sys.argv:
        write(p, data)
    check(read(p) == data, "aggregate")
    print(data["rejected_inputs"], data["artifact_positions"])
