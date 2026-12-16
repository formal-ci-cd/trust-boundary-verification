"""Inductively exclude two unresolved receipts, checking initial states and controls first."""

import json
import re
import sys
from pathlib import Path

from search import blocked, check, probe, read, sha


def run(root, controls, dest):
    dest.mkdir()
    examples = Path("outputs/provenance-v5/clean-v4/controls")
    records = {}
    for name, path, bad in [
        ("normal", examples / "normal" / "object.smv", "false"),
        ("skip_receiver", examples / "skip" / "object.smv", "false"),
        ("skip_source", controls / "artifact-skip" / "model.smv", "true"),
        ("dev", root / "bench/dev/object/294.smv", "true"),
        ("confirm", root / "bench/confirm/object/173.smv", "true"),
    ]:
        folder = dest / name
        folder.mkdir()
        base = path.read_text()
        aux = sorted(set(re.findall(r"next\(v3_seen_(object_\d+)\)", base)))
        if name == "skip_source":
            aux = ["object_0"]
        check(aux, "origins")
        if name == "dev":
            aux = blocked([0, 2, 4])
        claim = probe(base, aux, folder, bad)
        check(claim["base"] == sha(path), "changed")
        if name == "dev":
            prior = read(Path(__file__).resolve().parents[1] / "v5/strength.json")
            check(prior["claims"]["object"] == claim, "prior proof")
        if name == "confirm":
            check(len(aux) == 5, "sources")
        records[name] = dict(**claim, log=sha(folder / "solver.log"))
    (dest / "results.json").write_text(json.dumps(records, indent=2, sort_keys=True) + "\n")
    print({k: r["result"] for k, r in records.items()})


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
