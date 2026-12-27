"""Determine source-only labels without opening SMV, map files, permissions or logs."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v541"))
from measure541 import load_units

sys.path.insert(0, str(V / "v531"))
from observe531 import digest, encode, need


def label(row):
    if None in row:
        return "unparsed"
    if any(not side or any(name is None for j, i, name in side) for side in row):
        return "incomplete"
    a, b = [{n for j, i, n in side} for side in row]
    return "overlap" if a & b else "disjoint"


def groups(rows):
    need(len(rows) == 402, "population")
    return [("development", rows[:100]), ("evaluation", rows[100:])]


def summary(rows):
    result = {
        "digest": digest(encode(rows)),
        "parser": digest((D / "literal563.rb").read_bytes()),
    }
    for name, block in groups(rows):
        result[name] = {
            "pairs": dict(Counter(map(label, block))),
            "positions": [
                dict(
                    Counter(
                        "static" if n else "other"
                        for pair in block
                        for j, i, n in pair[side] or []
                    )
                )
                for side in (0, 1)
            ],
        }
    return result


def generate(index, corpus, out):
    units = load_units(index)
    paths = []
    for u in units:
        need([u["support"][f] for f in u["names"]] == u["inputs"], "side order")
        paths.append(
            [[str(corpus / "cohort/files" / (h + ".yml")), h] for h in u["inputs"]]
        )
    raw = subprocess.run(
        ["ruby", D / "literal563.rb"],
        input=encode(paths),
        capture_output=True,
        check=True,
    )
    rows = json.loads(raw.stdout)
    stats = summary(rows)
    if (D / "label-counts.json").exists():
        need(encode(stats) == (D / "label-counts.json").read_bytes(), "changed labels")
    out.mkdir(mode=0o700)
    (out / "private.json").write_bytes(encode(rows))
    (out / "label-counts.json").write_bytes(encode(stats))
    print(stats)


if __name__ == "__main__":
    generate(*map(Path, sys.argv[1:]))
