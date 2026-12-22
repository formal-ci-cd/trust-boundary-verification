"""Recount from two archived ledgers; no scenario names are taken as verdicts."""

import sys
from collections import Counter
from pathlib import Path

from serial import dump, read, require, sha


def main(old, new):
    a, b = (read(d.read_bytes()) for d in (old, new))
    destination = Path(__file__).parent / "cross.json"
    summary = read(destination.with_name("results.json").read_bytes())
    require(a.keys() == b.keys() and len(a) == summary["cases"] == 1512, "membership")
    counts = Counter()
    for k, x in a.items():
        atom, both = (b[k][t] for t in ("atomic", "split"))
        require(atom["answers"] == both["answers"] == x["answers"], "answers")
        require(x["smv"] == atom["smv"], "old model")
        require(atom["evidence"].keys() == both["evidence"].keys(), "hits")
        require(
            all(
                atom["evidence"][n][:2] == both["evidence"][n][:2]
                for n in atom["evidence"]
            ),
            "identity",
        )
        counts["smv_same" if atom["smv"] == both["smv"] else "smv_changed"] += 1
        counts["different_positions"] += atom["evidence"] != both["evidence"]
        counts["pairwise_properties"] += len(x["answers"])
    require(counts == summary["comparison"], "recount")
    result = {
        "cases": len(a),
        "old_smv_matches": len(a),
        "observations": counts,
        "ledger_hashes": [sha(p.read_bytes()) for p in (old, new)],
    }
    if "--record" in sys.argv:
        dump(destination, result)
    prior = read(destination.read_bytes())
    require(
        all(
            result[k] == prior[k] for k in ("cases", "old_smv_matches", "observations")
        ),
        "summary",
    )
    print(counts)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:3]))
