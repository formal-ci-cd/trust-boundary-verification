from filters import design, read, digest, emit, require, CONCRETE
from pathlib import Path
from collections import defaultdict
import sys


def main(d):
    plan = dict(design())
    rows = read(d / "grid/rows.json")
    require(
        digest(d / "plan.json")
        == "2e75ed519d9792859329fd5d6f87c85294c1768920292049846b5167d57153f7"
        and plan == read(d / "plan.json")
        and rows.keys() == plan.keys(),
        "inputs",
    )
    groups = defaultdict(dict)
    for k, r in rows.items():
        v = plan[k]
        val = r["methods"]["sat"]["answer"]
        require(
            val
            == r["methods"]["backward"]["answer"]
            == {q: "reach" if t else "unreachable" for q, t in v["expected"].items()},
            "predictions",
        )
        kind, hidden, policy, missing = v["args"]
        groups[f"{hidden}/{policy}/{missing}"][kind] = {
            n: z == "reach" for n, z in val.items()
        }
    count = 0
    for g in groups.values():
        for k, bit in g["opaque"].items():
            require(bit == any(g[z][k] for z in CONCRETE), "union")
            count += 1
    table = {
        k: {t: g[t]["empty_attempt"] for t in ["hidden", "opaque"]}
        for k, g in groups.items()
    }
    emit(
        d / "summary.json",
        dict(
            rows=digest(d / "grid/rows.json"),
            union=count,
            inputs=len(rows),
            terms=len(val),
            empty_attempt=table,
        ),
    )
    print(count, table["False/before/warn"], table["True/before/warn"])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
