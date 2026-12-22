"""Compact truth table by pair. The order of bits is the sorted list of property names."""

import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

from measure191 import PIN, count, frozen, plan, read, require, sha


def encode(rows):
    lines = []
    for k, r in sorted(rows.items()):
        a = r["answers"]
        lines.append(f"{k}\t" + "".join(str(int(a[name])) for name in sorted(a)) + "\n")
    return "".join(lines)


def check():
    p = Path(__file__).resolve().parent
    ref = plan()
    require(sha(frozen(ref)) == PIN, "fixed design")
    summary = read((p / "results.json").read_bytes())
    if len(sys.argv) > 1:
        rows = read((Path(sys.argv[1]) / "rows.json").read_bytes())
        require(summary["results"] == count(rows, ref), "totals")
        if "--record" in sys.argv:
            with (p / "answers.tsv").open("x") as f:
                f.write(encode(rows))
        require((p / "answers.tsv").read_text() == encode(rows), "registry")
    entries = [
        line.split("\t") for line in (p / "answers.tsv").read_text().splitlines()
    ]
    require(len(entries) == len(ref) and dict(entries).keys() == ref.keys(), "pair IDs")
    for n in (3, 4):
        c = Counter()
        affected = set()
        for k, bits in entries:
            r = ref[k]
            if len(r["args"][0]) + 1 != n:
                continue
            require(not set(bits) - {"0", "1"}, "bits")
            a = dict(zip(sorted(r["expected"]), [v == "1" for v in bits], strict=True))
            require(a == r["expected"], k)
            c["checked"] += 1
            c["properties"] += len(a)
            for i, j in combinations(range(n), 2):
                c["pairs"] += 1
                c["ready"] += a[f"at{i}_{j}"]
                c["together"] += a[f"both{i}_{j}"]
                separate = a[f"get{i}"] and a[f"get{j}"]
                shared = a[f"pair{i}_{j}"]
                c["separate"] += separate
                c["shared"] += shared
                if separate and not shared:
                    affected.add(k)
        require(
            all(summary["results"][str(n)]["counts"][k] == v for k, v in c.items()),
            "counts",
        )
        print(
            n,
            c,
            "affected YAML pairs",
            len(affected),
            "without permissions",
            len({k[:-2] for k in affected}),
        )


if __name__ == "__main__":
    check()
