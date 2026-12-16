"""A separate negative control without per-member instrumentation."""

import json
import sys
from collections import Counter
from pathlib import Path

from verify import PIN, check, read, sha, solve


def exercise(src, design, d):
    check(sha(design) == PIN, "design")
    cases = read(design)
    d.mkdir()
    stats = {}
    target = [k for k in cases if k.endswith("-different")]
    for k in target:
        wd = d / k
        wd.mkdir()
        f = src / k / "base.smv"
        check((src / k / "demo.yml").read_text() == cases[k]["yaml"], "source")
        m = read(src / k / "base.smv.map.json")
        idx = {j["id"]: i for i, j in enumerate(m["ir"]["jobs"])}
        p = idx["stage0"]
        r = idx["stage1"]
        [obj] = [o["id"] for o in m["objects"] if o["job"] == p]
        check("transfer" in m["variables"], "transfer latch")
        outcome = f"outcome_j{r}_s0"
        q = {
            "attempted": f"{obj} & {outcome} in {{v73756363657373, v6661696c757265}}",
            "any_transfer": "transfer",
        }
        model = (
            f.read_text()
            + "\nDEFINE\n"
            + "".join("  test_" + name + " := " + v + ";\n" for name, v in q.items())
        )
        (wd / "test.smv").write_text(model)
        stats[k] = {
            "original": sha(f),
            "model": sha(wd / "test.smv"),
            "bdd": solve(wd, "bdd", list(q)),
        }
    (d / "report.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(Counter(tuple(x["bdd"].get("answers", {}).values()) for x in stats.values()))


if __name__ == "__main__":
    exercise(*map(Path, sys.argv[1:]))
