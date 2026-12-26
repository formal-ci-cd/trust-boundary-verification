"""Repeat the AG runs after stricter parsing. Compare full transition fingerprints."""

import gzip
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v430"))
import verify430 as run

PINS = [(D / "compiler.sha256").read_text().strip(), run.SOLVER]


def check(stage, new, *, strict=True):
    old = run.read(gzip.decompress((run.D / f"{stage}.json.gz").read_bytes()))
    run.check(stage, old)
    totals = run.check(stage, new, pins=PINS)
    for k, previous in old["rows"].items():
        current = new["rows"][k]
        run.require(
            previous["origin"] == current["origin"]
            and previous["paths"].keys() == current["paths"].keys(),
            k,
        )
        for n, path in current["paths"].items():
            orig = previous["paths"][n]
            # Both SAT invocations must succeed. Solver diagnostic text is not a path.
            run.require(path[:3] == orig[:3] and path[5:] == orig[5:], (k, n))
            if path[3] != orig[3]:
                totals["xml_different"] += 1
                run.require(not strict, (k, n, "XML differs"))
    return totals


if __name__ == "__main__":
    if len(sys.argv) > 1:
        root, b, prev, g = sys.argv[1:]
        run.main(Path(root), Path(b).resolve(), Path(prev), g, pins=PINS)
        check(g, run.read((Path(root) / g / "results.json").read_bytes()))
    else:
        print(
            sum(
                (
                    check(
                        g,
                        run.read(gzip.decompress((D / f"{g}.json.gz").read_bytes())),
                        strict=False,
                    )
                    for g in run.STAGES
                ),
                Counter(),
            )
        )
