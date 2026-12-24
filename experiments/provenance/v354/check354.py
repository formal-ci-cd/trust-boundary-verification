"""Verify the closed matrix controls and both structural comparison denominators."""

import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v352"))
from panel352 import cases

PIN = "8b23c253d7d60b4e5a2f4bd628e21d6667c9fa4c0dd3c98a40835fe0bb41a02f"


def need(ok, why):
    if not ok:
        raise ValueError(why)


def read(rel):
    def unique(x):
        d = dict(x)
        need(len(x) == len(d), "duplicate")
        return d

    return json.loads((V / rel).read_bytes(), object_pairs_hook=unique)


def main():
    sample = read("v352/results.json")
    labels = {k: want for k, _, _, want in cases()}
    need(
        len(labels) == 29
        and labels
        == {k: r["expected"] for k, r in sample.items()}
        == {k: r["after"] for k, r in sample.items()},
        "policies",
    )
    need(
        sum(v is None for v in labels.values()) == 14
        and sum(len(v or "") for v in labels.values()) == 54,
        "rows",
    )
    a = read("v321/shell.json")
    b = read("v351/interim.json")
    c = read("v354/totals.json")
    paired = read("v354/original.json")
    need(
        a["current"] == b["previous"] == paired["previous"]
        and b["current"] == c["previous"]
        and c["current"] == paired["current"] == PIN,
        "builds",
    )
    for key in ("details", "total", "missing", "solver"):
        need(a[key] == paired[key], key)
    need(paired["delta"] == {"model-changed-plain": 10, "changed_arm": 0}, "changed")
    need(c["total"] == a["total"] and c["missing"] == a["missing"], "totals")
    need(
        c["details"]["arm-plain"]
        == {"flat-flat": 966, "rejected-flat": 5, "rejected-rejected": 29},
        "matrix recovered",
    )
    need(
        c["details"]["arm-composite"] == {"flat-flat": 18, "rejected-rejected": 62},
        "extra arms",
    )
    need(
        c["details"]["sites-artifact"]
        == {
            "all-all": 673,
            "missing-missing": 67,
            "rejected-missing": 2,
            "rejected-rejected": 83,
        },
        "sites",
    )
    need(
        c["details"]["change"]
        == {
            "complete-complete": 219,
            "missing-missing": 29,
            "rejected-rejected": 17,
            "partial-partial": 6,
            "rejected-missing": 1,
        },
        "roles",
    )
    need(
        c["details"]["sites-cache"]["rejected-all"] == 1
        and c["delta"] == {"changed_arm": 0},
        "cache",
    )
    print(
        "flat roots",
        c["total"]["translation"],
        "coverage",
        c["details"]["after-artifact"],
    )


if __name__ == "__main__":
    main()
