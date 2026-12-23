"""Check each original synthetic input across two isolated rebuilds."""

import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

FILES = (
    "source.yml",
    "reader.yml",
    "settings.json",
    "pair.smv",
    "pair.smv.map.json",
    "query.smv",
)


def require(test, desc):
    if not test:
        raise ValueError(desc)


def load(p):
    def unique(a):
        d = dict(a)
        require(len(d) == len(a), "duplicate id")
        return d

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def compare(first, second):
    before = load(first / "audited.json")
    after = load(second / "audited.json")
    require(len(before) == 1000 and before.keys() == after.keys(), "panel")
    for root in (first, second):
        require(
            {p.stem for p in root.glob("*.zip")} == before.keys(), "fixture inventory"
        )
        summary = load(root / "summary.json")
        require(not summary["mismatch"] and not summary["unknown"], "incomplete panel")
    counts = Counter()
    for k, a in sorted(before.items()):
        require(re.fullmatch("[0-9a-f]{64}", k), "fixture key")
        b = after[k]
        require(
            a["answers"] == b["answers"]
            and a["answers"]
            and a["diagnostics"] == b["diagnostics"],
            k,
        )
        require(a["traces"].keys() == b["traces"].keys(), "trace membership")
        counts["answers"] += len(a["answers"])
        counts["changed_trace_slots"] += sum(
            a["traces"][t] != b["traces"][t] for t in a["traces"]
        )
        counts["trace_slots"] += len(a["traces"])
        with (
            zipfile.ZipFile(first / (k + ".zip")) as z,
            zipfile.ZipFile(second / (k + ".zip")) as y,
        ):
            require(
                len(z.namelist()) == len(set(z.namelist()))
                and len(y.namelist()) == len(set(y.namelist())),
                "duplicates",
            )
            for name in FILES:
                require(z.read(name) == y.read(name), (k, name))
                counts[name] += 1
    return counts


if __name__ == "__main__":
    result = compare(*map(Path, sys.argv[1:3]))
    p = Path(__file__).with_name("panel-replication.json")
    if "--record" in sys.argv:
        with p.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    prior = load(p)
    for k in (*FILES, "answers", "trace_slots"):
        require(result[k] == prior[k], k)
    print(result)
