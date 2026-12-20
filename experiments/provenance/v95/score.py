from pathlib import Path
from collections import Counter, defaultdict
from parallel import design, emit, digest, read, require
import sys


def score(d):
    plan = dict(design())
    require(
        read(d / "plan.json") == plan
        and digest(d / "plan.json")
        == "42d03093b292c71f34974e4c271e6ebe4c11c182122b6b8db556a4983f7ed6b5",
        "frozen",
    )
    rows = read(d / "grid/rows.json")
    require(rows.keys() == plan.keys(), "coverage")
    table = defaultdict(Counter)
    examples = []
    for k, r in rows.items():
        x = plan[k]["x"]
        ref = plan[k]["options"]
        group = x["medium"] + "/" + x["origin"]
        ctl = r["methods"]["ctl"]["answer"]
        sat = r["methods"]["sat"]["answer"]
        require(len(ctl) == 30 and ctl.keys() == sat.keys(), "questions")
        require(
            not r["difference"]["ctl"]
            and set(ctl.values()) <= {"reach", "unreachable"},
            "trusted reference",
        )
        require(all(v in ("unknown", ctl[n]) for n, v in sat.items()), "conflict")
        for a in (table["all"], table[group]):
            a["groups"] += 1
            a["sat_unknown"] += sum(x == "unknown" for x in sat.values())
            a["sat_incomplete"] += bool(r["difference"]["sat"])
            for label in ["general", "external", "scoped", "left", "right"]:
                answers = [ctl[label + opt] == "reach" for opt in ref]
                require(
                    any(answers) == (ctl[label] == "reach") and not all(answers),
                    "group result",
                )
                a[label + "_groups"] += any(answers)
                a[label + "_variants"] += sum(answers)
        for opt in ref:
            loose = ctl["external" + opt] == "reach" and any(x["rights"])
            correct = ctl["scoped" + opt] == "reach"
            require(
                loose == ref[opt]["answers"]["loose"] and (loose or not correct),
                "subset",
            )
            if loose and not correct:
                examples.append([k, opt])
            for a in (table["all"], table[group]):
                a["variants"] += 1
                a["loose_variants"] += loose
                a["wrong_job"] += loose and not correct
    emit(
        d / "summary.json",
        dict(
            plan=digest(d / "plan.json"),
            rows=digest(d / "grid/rows.json"),
            buckets=table,
            wrong_job=examples,
        ),
    )
    print(table["all"])


if __name__ == "__main__":
    score(Path(sys.argv[1]))
