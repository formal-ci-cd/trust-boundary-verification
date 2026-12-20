from stages import read, emit, require, digest, unpack, NAMES
from collections import Counter, defaultdict
from pathlib import Path
import sys


def main(d):
    plan = read(d / "plan.json")
    require(
        digest(d / "plan.json")
        == "0a8eb7054b8a74fdc8a4920da38d843f081b19f8f3c769c3e04523d36a5e0e45"
        and set(plan) == {"base", "jobs", "revision"},
        "plan",
    )
    table = defaultdict(Counter)
    hashes = {}
    unique = set()
    for section in plan:
        rows = read(d / section / "rows.json")
        hashes[section] = digest(d / section / "rows.json")
        require(
            plan[section] == unpack(section)[1] and rows.keys() == plan[section].keys(),
            "cohort",
        )
        for key, r in rows.items():
            p = plan[section][key]
            unique.add(tuple(sorted(p["files"].items())))
            require(
                r["full"] == r["reduced"] == p["expected"] and r["agree"], "reference"
            )
            bits = [v == "reach" for v in r["full"]]
            require(len(bits) == 4 and bits == sorted(bits, reverse=True), "monotone")
            for group in ("all", section, key[0]):
                g = table[group]
                g["n"] += 1
                g["any_placement"] += r["aggregate"] == "reach"
                g["stopped_at_" + str(sum(bits))] += 1
                for n, v in zip(NAMES, bits, strict=True):
                    g[n] += v
    emit(
        d / "summary.json",
        dict(
            binary="22dbb4d2d5f832b81ec4bcd9296950e2b06e18c13a0a8d47903a309022e96962",
            plan=digest(d / "plan.json"),
            hashes=hashes,
            unique_file_sets=len(unique),
            groups=table,
        ),
    )
    print(table["all"], len(unique))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
