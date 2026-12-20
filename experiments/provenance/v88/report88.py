"""Only compare uncancelled labels to the registered reference."""

from pathlib import Path
from collections import Counter, defaultdict
import sys
from probe88 import PIN, read, require, emit, digest, design


def main(d):
    require(digest(d / "plan.json") == PIN, "plan")
    cases = dict(design())
    results = read(d / "grid/rows.json")
    require(cases.keys() == results.keys(), "cohort")
    groups = defaultdict(Counter)
    gate = defaultdict(Counter)
    cancel = Counter()
    for k, x in cases.items():
        y = results[k]
        opt = x["options"]
        require(
            y["status"] == "modelled"
            and set(y["methods"]) == {"sat", "backward"}
            and y["answers"]
            == y["methods"]["sat"]["answer"]
            == y["methods"]["backward"]["answer"],
            "solver",
        )
        v = y["answers"]
        require(
            set(v.values()) <= {"reach", "unreachable"} and not y["diff"], "answers"
        )
        require(
            all(
                v[t] == ("reach" if truth else "unreachable")
                for t, truth in x["expected"].items()
            ),
            "reference",
        )
        require(v["any_place"] == y["ctl"]["answer"], "control")
        a = groups[opt["kind"] + "/" + opt["origin"]]
        a["cases"] += 1
        a.update(t for t, value in v.items() if value == "reach")
        cancel[v["placed"] + "/" + v["any_place"]] += 1
        if opt["store"] and opt["enabled"]:
            b = gate[
                "/".join([opt["kind"], opt["origin"], opt["failure"], opt["gate"]])
            ]
            b["conditions"] += 1
            b["hits"] += v["placed"] == "reach"
    require(
        all(b["conditions"] == 4 and b["hits"] in [0, 4] for b in gate.values()), "gate"
    )
    emit(
        d / "summary.json",
        dict(
            plan=PIN,
            table=digest(d / "grid/rows.json"),
            conditions=len(results),
            terms_per_method=sum(len(r["answers"]) for r in results.values()),
            buckets=groups,
            gate=gate,
            compare=cancel,
        ),
    )
    print(dict(cancel), dict(groups))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
