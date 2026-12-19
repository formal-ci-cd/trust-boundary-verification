"""Precompute the Cache-only controls. No access to the compiler or its results."""

import json
import sys
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v49"))
from design import render, write, sha
from oracle import Case, explore


def expectation(c, unknown, reads):
    yes = explore(c, reads)["answers"]
    yes["whole"] = yes["receipt"]
    yes["whole_untyped"] = yes["whole"] if unknown else "unreachable"
    yes["leak"] = "unreachable"
    yes["miss_after_success"] = "reach" if unknown or not c.save else "unreachable"
    return yes


def freeze(folder):
    folder.mkdir()
    rows = {}
    for values in product((False, True), repeat=9):
        c = Case(True, *values)
        k = "".join(str(int(i)) for i in c)
        closed = render(c, "base").replace("path: store}", "path: store/color.txt}")
        opaque = closed.replace(
            "run: |\n          mkdir -p store\n          echo blue > store/color.txt",
            "run: make",
        )
        if opaque == closed or closed.count("path: store/color.txt}") != 2:
            raise ValueError(k)
        row = {"case": c._asdict()}
        for label, body in [("written", closed), ("assumed", opaque)]:
            p = folder / f"{label}-{k}.yml"
            p.write_text(body)
            row[label] = dict(
                sha=sha(p),
                on=expectation(c, label == "assumed", True),
                off=expectation(c, label == "assumed", False),
            )
        rows[k] = row
    write(folder / "plan.json", rows)
    print(sha(folder / "plan.json"))


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))
