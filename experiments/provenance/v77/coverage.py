"""Explicitly retain zero counts, and cross-tabulate independent observations."""

from pathlib import Path
from collections import Counter
import sys
from receipt77 import require, read, emit, digest


def main(d):
    summary = read(d / "summary.json")
    for k, v in summary["evidence"].items():
        require(digest(d / (k + ".json")) == v, "snapshot")
    sites = read(d / "sites.json")
    cohort = read(d / "cohort.json")["external"]
    require(sites.keys() == cohort.keys(), "set")
    with_named = {k for k, v in sites.items() if v["counts"]["members"]}
    explicit = {k for k, v in sites.items() if v["counts"]["objects_explicit"]}
    both = with_named & explicit
    data = dict(
        inputs=len(sites),
        named=len(with_named),
        later_explicit=len(explicit),
        both=len(both),
        neither=len(sites.keys() - with_named - explicit),
        candidate_pairs=sum(len(r["pairs"]) for r in sites.values()),
        members_with_later_explicit=sum(
            sites[k]["counts"]["members_explicit"] for k in with_named
        ),
        members_with_later_opaque=sum(
            sites[k]["counts"]["members_opaque"] for k in with_named
        ),
    )
    for k, r in sites.items():
        require(
            r["counts"]["links"] == len(r["pairs"])
            and r["counts"]["members"] == cohort[k]["members"],
            "counts",
        )
    data["control"] = dict(
        Counter(
            r["expected"] + "/" + r["actual"]
            for r in summary["calibration"]["rows"].values()
        )
    )
    emit(d / "coverage.json", data)
    print(data)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
