"""Paired measurements. End-to-end time excludes model generation and job queue wait."""

from study87 import read, require, emit, digest, cases, LEVELS
from pathlib import Path
from collections import Counter
from statistics import median
import sys


def report(d):
    plan = read(d / "plan.json")
    require(
        digest(d / "plan.json")
        == "548b68d1d46ebf58c0caf4ab2b54176c3161d839019fab57a85f9c827d9962ef"
        and plan == {k: r for k, f, r in cases()},
        "archive",
    )
    records = {
        name: read(d / name / "rows.json") for name in ["models", "combined", "bdd"]
    }
    require(all(r.keys() == plan.keys() for r in records.values()), "coverage")
    for k, r in plan.items():
        require(
            digest(d / "models" / k / "pair.smv") == records["models"][k]["model"],
            "material",
        )
        for arm in ("combined", "bdd"):
            row = records[arm][k]
            stage = d / arm / k
            require(
                digest(stage / "direct/verify.log") == row["log"]
                and row["match"] == (row["answer"] == r["expect"]),
                "answer",
            )
            require(row["answer"] in ("unknown", r["expect"]), "inconsistent")
            if "aux" in row:
                extra = row["aux"]
                require(row["reason"] in ("inconclusive", "timeout"), "branch")
                if row["answer"] == "reach":
                    require(
                        extra["valid"]
                        and extra["depth"] == r["n"] + 5
                        and digest(stage / "trace.xml") == extra["xml"]
                        and digest(stage / "execute.log") == extra["replay"]["log"],
                        "replay",
                    )
            if row["answer"] == "unreachable":
                require(row["reason"] == "completed-safety-only", "no proof")

    def stats(keys):
        out = {}
        for arm in ["combined", "bdd"]:
            times = [records[arm][k]["total_ms"] / 1000 for k in keys]
            out[arm] = dict(
                cells=len(times),
                answers=Counter(records[arm][k]["answer"] for k in keys),
                sum_s=round(sum(times), 3),
                max_s=round(max(times), 3),
                median_s=round(median(times), 3),
            )
        out["faster"] = sum(
            records["combined"][k]["total_ms"] < records["bdd"][k]["total_ms"]
            for k in keys
        )
        return out

    scores = dict(
        answers=stats(plan),
        lengths={
            str(n): stats([k for k, x in plan.items() if x["n"] == n]) for n in LEVELS
        },
        by_outcome={
            t: stats([k for k, x in plan.items() if x["expect"] == t])
            for t in ["reach", "unreachable"]
        },
        initial=Counter(
            v["reason"] + "/" + v["answer"] for v in records["combined"].values()
        ),
        hashes={phase: digest(d / phase / "rows.json") for phase in records},
    )
    emit(d / "summary.json", scores)
    print(scores["answers"], scores["initial"], scores["by_outcome"])


if __name__ == "__main__":
    report(Path(sys.argv[1]))
