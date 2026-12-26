"""Audit the normal BDD path, preserving the original 1/29-question panel."""

import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / s) for s in ("v423", "v427")]
import cli423 as ctl
import replay427 as sat

PINS = [(D.parent / "v440/compiler.sha256").read_text().strip(), ctl.TOOLS[1]]


def check(source, phase):
    old = ctl.read((ctl.D / f"{phase}.json").read_bytes())
    ctl.check(old, phase)
    new = ctl.read(
        (
            source / f"{phase}.json" if source == D else source / phase / "results.json"
        ).read_bytes()
    )
    ctl.check(new, phase, pins=PINS)
    for name, r in new["rows"].items():
        prev = old["rows"][name]
        ctl.require(
            "unknown" not in r
            and r["answers"] == prev["answers"]
            and r["lengths"] == prev["lengths"],
            name,
        )
    return {n: (phase, r) for n, r in new["rows"].items()}


def items(source, stage):
    return {
        k: v
        for phase in ctl.LEVELS
        for k, v in check(source, phase).items()
        if ("pilot" if k.startswith("10-wide-K_") else "rest") == stage
    }


def verify(source, replay, stage):
    rows = ctl.read(
        (
            replay / f"sat-{stage}.json"
            if replay == D
            else replay / stage / "results.json"
        ).read_bytes()
    )
    sat.validate(rows, items(source, stage))
    old = ctl.read((sat.D / f"{stage}.json").read_bytes())
    count = Counter()
    for k, row in rows.items():
        for n, t in row["paths"].items():
            ctl.require(
                t[:5] == old[k]["paths"][n][:5], (k, n, "fixed state/input XML")
            )
            count.update(paths=1, transitions=t[0])
    return count


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(sum((verify(D, D, g) for g in ("pilot", "rest")), Counter()))
    elif sys.argv[1] == "sat":
        root, source, g = sys.argv[2:]
        sat.main(Path(root), Path(source), g, panel=items)
        print(verify(Path(source), Path(root), g))
    else:
        root, src, b, g, *opts = sys.argv[1:]
        ctl.require(opts in ([], ["--audit"]), "args")
        ctl.main(Path(root), Path(src), Path(b).resolve(), g, bool(opts), pins=PINS)
        check(Path(root), g)
