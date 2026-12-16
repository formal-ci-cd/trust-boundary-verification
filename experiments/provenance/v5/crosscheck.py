"""Inspect the original cancellation counterexamples and paired Cache versions."""

import sys
from pathlib import Path

from single import digest, load, require


def run(root):
    whole = load(root / "regions-original-bdd/results.json")["rows"]
    checked = 0
    for key, row in whole.items():
        if row["ok"]:
            continue
        f = root / "regions-original-bdd" / key / "answer.log"
        require(digest(f) == row["log"], "log")
        for prop in row["diff"]:
            require(prop in ["neither", "second"] and row["answers"][prop], "direction")
            witness = (
                f.read_text()
                .split("invariant !test_" + prop + " ", 1)[1]
                .split("-- invariant ", 1)[0]
            )
            require("cancelled_j0 = TRUE" in witness, "missing cancellation")
            checked += 1
    original = load(root / "operands-bdd/results.json")["rows"]
    fixed = load(root / "aligned-bdd/results.json")["rows"]
    flips = 0
    for k, row in fixed.items():
        old = original[k]
        if old["ok"]:
            continue
        require(
            row["ok"] and not old["answers"]["admitted"] and row["answers"]["admitted"],
            "unexpected flip",
        )
        for name, seen in [("operands", False), ("aligned", True)]:
            m = load(root / (name + "-bdd") / k / "model.smv.map.json")
            require(bool(m.get("member_receipts")) == seen, "receipt")
        flips += 1
    require(checked == 30 and flips == 11, "evidence count")
    print(checked, "cancelled traces", flips, "restore spelling flips")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
