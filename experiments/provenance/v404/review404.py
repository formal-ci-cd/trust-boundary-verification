"""Verify corrections on regular steps as well as calls, then reconcile the anonymous cohorts."""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v403"))
from refs404 import D, cases, check, need, signature
from review403 import load, structure


def main():
    a, b = load(D, "before"), load(D, "after")
    need(
        signature()
        == "574efd71e30709ffeafa0beca4419f1e08362130efdd9dc0cbf2929c09d657ec",
        "input",
    )
    need(
        a["bin"] == load(D.parent / "v403", "after")["bin"]
        and b["bin"]
        == "514032ee722d6b6f761d6ef15a9b40d3dfdf2a927c4a7a7f48fd18900eef7611",
        "compiler",
    )
    check(a, False)
    check(b, True)
    changed = Counter()
    for k, _, want in cases():
        if k.endswith("-0"):
            before, after = a["rows"][k], b["rows"][k]
            keys = [q for q, v in want.items() if before["answers"][q] != v]
            if keys:
                changed[k.split("-")[0]] += len(keys)
                need(before["model"] != after["model"], "correction")
            else:
                need(before["model"] == after["model"], "unchanged")
    need(changed == {"case": 12, "free": 6}, "answer corrections")
    rec = structure(D, D.parent / "v403", b["bin"])
    t = rec["details"]
    need(
        rec["delta"]
        == {"changed_arm": 1, "model-changed-plain": 13, "model-changed-composite": 1},
        "versions",
    )
    need(
        t["change"]
        == {
            "complete-complete": 220,
            "missing-complete": 1,
            "missing-missing": 28,
            "partial-partial": 6,
            "rejected-rejected": 17,
        },
        "roots",
    )
    need(
        t["sites-artifact"]
        == {
            "all-all": 674,
            "missing-all": 1,
            "missing-missing": 67,
            "rejected-rejected": 83,
        },
        "positions",
    )
    need(
        t["after-artifact"]
        == {
            "total": 272,
            "complete": 221,
            "partial": 6,
            "missing": 28,
            "rejected": 17,
            "all_refs": 202,
            "no_symbolic_sites": 180,
            "no_expression_diag": 105,
        },
        "inventory",
    )
    print("18 earlier disagreements corrected; 221/272 complete, 675/825 positions.")


if __name__ == "__main__":
    main()
