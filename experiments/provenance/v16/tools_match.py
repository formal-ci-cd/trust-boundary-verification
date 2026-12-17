"""Reuse recorded diagnostics only for byte-identical inert synthetic YAML."""

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

from paired import get
from scan import digest, require, write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from contrast import assess


def run(args):
    args.out.mkdir()
    dst = args.out / "recount.json"
    assess(args.prior, dst)
    require(
        digest(dst) == digest(Path(__file__).resolve().parents[1] / "v6/contrast.json"),
        "diagnostic summary changed",
    )
    rows = get(args.impact / "all.json")
    index = get(args.prior / "static/index.json")
    cohorts = defaultdict(dict)
    require(
        len(rows) == len({r["key"] for r in rows}) == 288 and len(index) == 576,
        "cohort",
    )
    for r in rows:
        key = r["key"]
        for side in ["a", "b"]:
            ref = index[key + "-" + side]
            for mode in ["watch", "input"]:
                files = (args.impact / key / mode / side).glob("*.yml")
                require(
                    {f.name: digest(f) for f in files} == ref["sha"],
                    "not byte-identical",
                )
                require(r[mode]["complete"] != ref["blocked"], "eligibility changed")
        word, split, op, right = key.split("-")
        cohorts[word, split, right][op] = r["input"]
    counts = Counter()
    for triple in cohorts.values():
        require(set(triple) == {"forward", "constant", "replace"}, "terminal action")
        if not triple["forward"]["complete"]:
            require(not any(r["complete"] for r in triple.values()), "mixed")
            counts["not_completed"] += 1
            continue
        require(all(r["complete"] for r in triple.values()), "mixed")
        require(
            triple["forward"]["linked"]
            and triple["forward"]["changed"]
            and triple["constant"]["linked"]
            and not triple["constant"]["changed"]
            and not triple["replace"]["linked"]
            and not triple["replace"]["changed"],
            "output",
        )
        counts["distinguishable"] += 1
    for suite in get(dst).values():
        data = suite["contrast"]["complete"]
        require(
            data["same_rules_locations"]
            == data["triples"]
            == 2 * counts["distinguishable"],
            "different comparison unit",
        )
    report = {
        "triples": counts,
        "yaml_inputs": len(index),
        "warning_summary_sha256": digest(dst),
        "reran_analyzers": False,
    }
    write(args.out / "tools.json", report)
    print(report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("prior", type=Path)
    p.add_argument("impact", type=Path)
    p.add_argument("out", type=Path)
    run(p.parse_args())
