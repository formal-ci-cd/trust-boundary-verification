"""Recompute both contracts, including cases with absent or skipped material."""

import sys
from pathlib import Path
from collections import Counter
from compare import generate, design, emit, read, digest, require, V


def report(d):
    result = {}
    for stage, source in [("single", generate()), ("double", dict(design()))]:
        root = d / stage
        table = read(root / "rows.json")
        require(table.keys() == source.keys(), "cohort")
        c = Counter()
        for k, r in table.items():
            x = source[k]["options"]
            require(r["type"] == x["medium"], "medium")
            c[r["type"]] += 1
            if r["type"] == "cache":
                continue
            require(not r["issues"], "answer")
            left, right = r["default"], r["required"]
            require(
                left["place"] == right["place"] == r["ctl"]
                and left["initial"] == right["initial"] == "reach",
                "primary",
            )
            require(
                left["available_success"] == right["available_success"]
                and right["available_failure"] == "unreachable",
                "response",
            )
            c["successful_with_object"] += left["available_success"] == "reach"
            c["default_failure_with_object"] += left["available_failure"] == "reach"
            c["required_failure_with_object"] += right["available_failure"] == "reach"
            c["same_primary"] += left["place"] == right["place"]
            c["place"] += right["place"] == "reach"
            c["flip"] += left["available_failure"] != right["available_failure"]
        result[stage] = dict(
            counts=c,
            version=read(root / "version.json"),
            table=digest(root / "rows.json"),
        )
        print(stage, dict(c))
    emit(d / "summary.json", result)


if __name__ == "__main__":
    report(Path(sys.argv[1]))
