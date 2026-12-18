"""Keep the historical interpretation, version comparison and new replay separate."""

import argparse
from pathlib import Path

from panel import EXP, HERE, digest, read, require, write


def main(a):
    current = read(a.run / "panel/results.json")
    versions = read(a.run / "archived.json")
    pins = read(HERE / "source-pins.json")
    require(
        len(current["rows"]) == len(versions) == 22
        and set(current["rows"]) == set(pins),
        "versions",
    )
    results = {}
    for key, row in current["rows"].items():
        require(pins[key] == row["files"], "pins")
        ref = row["group"] == "reference"
        prev = versions["reference-" + key if ref else key]
        require(
            prev["status"] == "converted"
            and row["matches_historical_model"]
            == prev["current" if ref else "current_boundary"],
            "reference",
        )
        item = {
            "model": row["model"],
            "flat": row["flattened"],
            "same_v3": prev["unchanged"],
            "same_historical": row["matches_historical_model"],
            "objects": row["objects"],
            "jobs": row["jobs"],
            "coverage": row["coverage"],
            "l2_ground_truth": "unadjudicated",
        }
        if "historical_signals" in row:
            item["archived_reports"] = row["historical_signals"]
        if ref:
            fixed = read(a.run / "known-control" / (key + ".json"))
            require(fixed["model"] == row["model"], "reference model")
            before = read(EXP / "stage4/composite/comparison.json")["models"][
                key + "-bound"
            ]
            item["regression"] = {
                "verdict": fixed["verdict"],
                "same_answers": before["answers"] == fixed["answers"],
                "answers": fixed["answers"],
            }
        results[key] = item
    pairs = a.run / "paired/comparison"
    frozen = EXP / "provenance/v20/summary.json"
    require(digest(pairs / "summary.json") == digest(frozen), "synthetic results")
    comparison = {
        "models": results,
        "counts": current["counts"],
        "binary": current["binary"],
        "solver": current["solver"],
        "synthetic_v20": {
            n: digest(pairs / n)
            for n in ("summary.json", "paired.json", "signals.json")
        },
    }
    print(
        sum(r["same_v3"] for r in results.values()),
        sum(r["same_historical"] for r in results.values()),
    )
    write(a.dest, comparison)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    p.add_argument("dest", type=Path)
    main(p.parse_args())
