from revisions import read, emit, digest, require, design
from collections import Counter
from pathlib import Path
import sys


def main(d):
    plan = dict(design())
    rows = read(d / "grid/rows.json")
    require(
        digest(d / "plan.json")
        == "13774349c27177998b31d233d81517543a519c491691a1c90fac2b8657c764d9"
        and plan == read(d / "plan.json")
        and rows.keys() == plan.keys(),
        "cohort",
    )
    g = Counter()
    for k, r in rows.items():
        ans = r["solvers"]["backward"]["answer"]
        require(
            r["solvers"]["sat"]["answer"] == ans
            and set(ans.values()) <= {"reach", "unreachable"},
            "answers",
        )
        require(r["full"] == [ans["free"], ans["free"], ans["free_write"]], "ctl")
        require(
            all(r["targets"][x]["answer"] == ans[x] for x in ("free_old", "free_new")),
            "identity",
        )
        require(
            not r["differences"]
            and all(
                (ans[t] == "reach") == bit for t, bit in plan[k]["expected"].items()
            ),
            "oracle",
        )
        g["n"] += 1
        for t, v in ans.items():
            g[t] += v == "reach"
        g["either_generation"] += ans["old"] == ans["new"] == "reach"
        g["cancel_old_only"] += (
            ans["free_old"] == "reach" and ans["old"] == "unreachable"
        )
        g["cancel_new_only"] += (
            ans["free_new"] == "reach" and ans["new"] == "unreachable"
        )
    emit(
        d / "summary.json",
        dict(
            plan=digest(d / "plan.json"),
            rows=digest(d / "grid/rows.json"),
            counts=g,
            questions=len(ans),
        ),
    )
    print(g)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
