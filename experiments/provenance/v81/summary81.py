"""Retain the frozen score separately from the amended calculation."""

from pathlib import Path
from collections import Counter, defaultdict
import sys
from batch81 import require, read, digest, emit, PIN, design
from deletion import prepare, expected

REV = "bb0cc1e512a557faad4ee9ba54dff5d8c7ca5b4102a50c57fa817c8575d6ff8a"


def report(d):
    plan = read(d / "plan.json")
    require(
        plan == dict(design()) and digest(d / "plan.json") == PIN, "first registration"
    )
    checks = read(d / "diagnostic.json")
    require(checks == prepare(d) and digest(d / "diagnostic.json") == REV, "diagnostic")
    data = read(d / "grid/records.json")
    diag = read(d / "delete-trials/results.json")
    ctls = read(d / "full-grid/rows.json")
    require(
        len(plan) == 6144
        and plan.keys() == data.keys() == ctls.keys()
        and checks.keys() == diag.keys(),
        "coverage",
    )
    tested = Counter()
    diff = Counter()
    rows = Counter()
    by_type = defaultdict(Counter)
    status = Counter()
    groups = defaultdict(list)
    for k, x in plan.items():
        row = data[k]
        a = x["options"]
        require(
            row["status"] == "tested" and set(row["methods"]) == {"sat", "backward"},
            "methods",
        )
        answers = row["answers"]
        require(
            all(m["answer"] == answers for m in row["methods"].values()), "consensus"
        )
        require(
            answers.keys() == x["expected"].keys()
            and set(answers.values()) <= {"reach", "unreachable"},
            "missing",
        )
        require((k in checks) == bool(row["errors"]), "independent selection")
        actual = {q: v == "reach" for q, v in answers.items()}
        wrong = [q for q, v in actual.items() if x["expected"][q] != v]
        require(sorted(wrong) == sorted(row["errors"]), "original")
        diff.update(wrong)
        touched = {q: v for q, v in actual.items() if expected(a, False)[q] != v}
        rows["conditions"] += 1
        rows["terms"] += len(actual)
        rows["original_errors"] += bool(wrong)
        rows["revised_errors"] += bool(touched)
        rows["original_place_positive"] += x["expected"]["place"]
        rows["place_positive"] += actual["place"]
        require(ctls[k]["answer"] in ("unknown", answers["place"]), "unprojected")
        status[ctls[k]["status"]] += 1
        y = by_type[a["medium"] + "/" + a["origin"]]
        y["conditions"] += 1
        y.update(q for q, v in actual.items() if v)
        if wrong:
            y["original_errors"] += 1
        groups[(x["files"]["reader.yml"], x["files"]["settings.json"])].append(k)
    controls = Counter()
    for k, cell in diag.items():
        require(
            cell["normal"]["model"] == data[k]["model"]
            and cell["forced"]["model"] != cell["normal"]["model"],
            "paired model",
        )
        require(set(cell) == {"normal", "forced"}, "arms")
        for arm, r in cell.items():
            require(set(r["methods"]) == {"sat", "backward"}, "methods")
            for method, obs in r["methods"].items():
                require(
                    set(obs["answer"].values()) <= {"reach", "unreachable"}
                    and {q: v == "reach" for q, v in obs["answer"].items()}
                    == r["expected"],
                    "probe mismatch",
                )
                controls[arm + "/" + method] += len(obs["answer"])
    pairs = defaultdict(Counter)
    for g in groups.values():
        require(
            len(g) == 8 and len({plan[k]["files"]["source.yml"] for k in g}) == 8,
            "producer variants",
        )
        x = plan[g[0]]["options"]
        y = pairs[x["medium"] + "/" + x["origin"]]
        y["total"] += 1
        y["place"] += any(data[k]["answers"]["place"] == "reach" for k in g)
        y["both"] += any(data[k]["answers"]["both"] == "reach" for k in g)
        y["from_fork"] += any(data[k]["answers"]["from_fork"] == "reach" for k in g)
    output = dict(
        inputs=PIN,
        diagnostic=REV,
        rows=rows,
        models=len(set(r["model"] for r in data.values())),
        original_disagreements=diff,
        diagnostic_terms=controls,
        by_type=by_type,
        fixed_receivers=pairs,
        ctl=status,
        ctl_replies=Counter(r["answer"] for r in ctls.values()),
        evidence={
            q: digest(d / q)
            for q in [
                "grid/records.json",
                "delete-trials/results.json",
                "full-grid/rows.json",
            ]
        },
    )
    emit(d / "summary.json", output)
    print(dict(rows), dict(diff), dict(status), dict(output["ctl_replies"]))
    print(dict(by_type), dict(pairs))


if __name__ == "__main__":
    report(Path(sys.argv[1]))
