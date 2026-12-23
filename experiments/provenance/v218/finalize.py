"""Verify the completed isolated run without modifying its archived measurements."""

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from compare import P, align, load, read, require, structured


def attest(root):
    d = root / "outputs"
    rev = (d / "revision").read_text().strip()
    require(rev == "ea0fbd9556e6dacf074540ff73ffa2d29c086bc1", "revision")
    steps = [row.split() for row in (d / "steps.log").read_text().splitlines()]
    names = [
        "rust",
        "examples",
        "auxiliary",
        "terminal",
        "traces",
        "induction",
        "recount",
        "complete",
    ]
    require([v for _, v in steps] == names, "all stages")
    times = [datetime.fromisoformat(t) for t, _ in steps]
    require(times == sorted(times), "timer")
    test = (d / "tests.log").read_text()
    tests = re.findall(
        r"test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored;", test
    )
    counts = [sum(map(int, r)) for r in zip(*tests, strict=True)]
    require(
        "test result: FAILED" not in test and len(tests) == 6 and counts == [772, 0, 1],
        "tests",
    )
    for prefix in ("generation-lab", "receipt-control"):
        [sheet] = d.glob(prefix + "-*/report.md")
        require(
            sheet.read_bytes()
            == (root / "examples" / prefix / "expected.md").read_bytes(),
            "demo",
        )

    def table(name):
        return read((d / name).read_bytes())

    base, replay = load(P / "paths.jsonl")
    comparison = align(base, structured(d))
    require(
        len(table("aux/rows.json")) == 54 and len(table("terminal/rows.json")) == 504,
        "inputs",
    )
    evidence = table("grid/results.json")
    loops = table("loops/summary.json")
    late = table("late/results.json")
    require(
        len(loops) == 28 and evidence.keys() == loops.keys() == late.keys(), "proofs"
    )
    require(
        all(r["valid"] == "proved" and "unknown" not in r for r in loops.values()),
        "labels",
    )
    require(sum(x["induction"] == "proved" for x in late.values()) == 14, "late")
    require(sum("hit" in x for x in evidence.values()) == 14, "positive")
    return {
        "revision": rev,
        "tests": counts,
        "binary": hashlib.sha256(
            (root / "target/release/workflow-smv").read_bytes()
        ).hexdigest(),
        "seconds": {
            name: int((times[i + 1] - times[i]).total_seconds())
            for i, name in enumerate(names[:-1])
        },
        "elapsed": int((times[-1] - times[0]).total_seconds()),
        "first": align(base, replay),
        "final": comparison,
        "labels": len(loops),
        "loops": sum(1 + int("hit" in r) for r in loops.values()),
    }


if __name__ == "__main__":
    result = attest(Path(sys.argv[1]))
    p = P / "results.json"
    if "--record" in sys.argv:
        with p.open("x") as h:
            json.dump(result, h, indent=2, sort_keys=True)
            h.write("\n")
    prior = read(p.read_bytes())
    for k in ("revision", "tests", "first", "labels", "loops"):
        require(result[k] == prior[k], k)
    print(result)
