"""Report variation across builds only where one or more concrete outcomes exist."""

import sys
from collections import Counter
from pathlib import Path

from check179 import PIN, dump, need, read
from endings import digest


def eligible(src):
    blob = (src / "plan.json").read_bytes()
    need(digest(blob) == PIN, "plan")
    ref = read(blob)
    actual = read((src / "trials/rows.json").read_bytes())["rows"]
    need(actual.keys() == ref.keys(), "size")
    groups = {}
    for k, r in ref.items():
        v = actual[k]
        assume, require = r["params"][-2:]
        g = ("assume" if assume else "free") + ("_require" if require else "_optional")
        c = groups.setdefault(g, Counter())
        if "unknown" in v:
            c["unknown"] += 1
            continue
        a = v["answers"]
        if not r["expected"]["done"]:
            c["no_reference"] += 1
            need(not a["done"], "unexpected finish")
            continue
        c["eligible"] += 1
        c["mixed_outcome_agreement"] += (
            bool(a["yes"] and a["no"]) == r["mixed_concrete"]
        )
        c["all_expected_queries_match"] += all(
            a[n] == x for n, x in r["expected"].items()
        )
    return groups


if __name__ == "__main__":
    result = eligible(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        dump(Path(sys.argv[2]), result)
    else:
        need(
            read((Path(__file__).parent / "eligible.json").read_bytes()) == result,
            "recount",
        )
    print(result)
