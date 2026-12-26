"""Measure the two-job forecast using the same CTL checks as the serial experiments."""

import gzip
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v442", "v433")]
import design442 as design
import trial433 as trial

PINS = [(D.parent / "v440/compiler.sha256").read_text().strip(), trial.PINS[1]]
REGISTRATION = "b92998a9ffba0a4b1694ddaa727c1bbf6edd98f8de4f6239075f4f25ff84f116"


def audit():
    total = Counter()
    for stage in ("pilot", "rest"):
        doc = trial.read(gzip.decompress((D / f"{stage}.json.gz").read_bytes()))
        total.update(trial.check(doc, stage, design=design, pins=PINS))
    trial.require(total["settings"] == 768 and total["planned"] == 33024, "panel size")
    print(total)


if __name__ == "__main__":
    trial.require(trial.pin(design) == REGISTRATION, "frozen")
    if len(sys.argv) > 1:
        root, b, stage, *opts = sys.argv[1:]
        trial.require(opts in ([], ["--audit"]), "audit")
        trial.main(
            Path(root),
            Path(b).resolve(),
            stage,
            bool(opts),
            design=design,
            pins=PINS,
            parallel=True,
        )
    else:
        audit()
