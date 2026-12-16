"""Attribute model changes to a compiler round, never to an incident or a live system."""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from partition import digest, lines, load, objects, reconstruct, require, translate

# isort: split
from cohort import consistency, induction


def run(root, out):
    prev = Path("outputs/provenance-v4")
    v3 = Path("outputs/provenance-v3")
    config = lines(v3 / "accepted/rows.jsonl")
    a = load(prev / "xeon/final.json")
    b = load(root / "c4/initial.json")
    pairs = {
        (k, int(i))
        for k in ("save", "object")
        for i, r in a[k].items()
        if r["existence"] != b[k][i]["existence"]
    }
    results = []
    for i, files, name, _ in reconstruct(Path("outputs/provenance-v2"), v3):
        for kind, n in sorted(pairs):
            if n != i:
                continue
            with tempfile.TemporaryDirectory() as td:
                d = Path(td)
                for entry, f in files.items():
                    (d / entry).write_bytes(f.read_bytes())
                old = prev / "final" / kind / f"{i}.smv"
                new = root / "c4" / kind / f"{i}.smv"
                require(
                    digest(old) == a[kind][str(i)]["model"]
                    and digest(new) == b[kind][str(i)]["model"],
                    "model",
                )
                signatures = []
                for binary in [
                    prev / "target/debug/workflow-smv",
                    root / "one",
                    root / "two",
                    root / "three",
                    root / "four",
                ]:
                    m, t = translate(
                        binary.resolve(),
                        d,
                        name,
                        config[i],
                        ["--trace-object-receipts"] if kind == "object" else [],
                        solver=True,
                    )
                    model = (
                        objects.questions(m, t)[0]
                        if kind == "object"
                        else induction.augment(consistency.probes(m, t)[0])
                    )
                    signatures.append(
                        "old"
                        if old.read_text() == model
                        else "new"
                        if new.read_text() == model
                        else "other"
                    )
                require(signatures[0] == "old" and signatures[-1] == "new", "endpoints")
                results.append(
                    {
                        "kind": kind,
                        "sequence": signatures,
                        "old": a[kind][str(i)]["existence"],
                        "new": b[kind][str(i)]["existence"],
                    }
                )
    require(len(results) == len(pairs), "cases")
    counts = Counter((x["kind"], x["old"], x["new"], tuple(x["sequence"])) for x in results)
    print(counts)
    out.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
