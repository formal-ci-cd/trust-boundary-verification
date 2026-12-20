"""Verify the SAME frozen formulas under each assignment, not just their existential union."""

from collections import Counter
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse, re
from recheck import check, disjoint
from check import require, read, store, sha, named, recipes, assess


def check_case(a, kind, key, record, src, trial, owner):
    d = a.out / "finite" / kind / owner
    label = trial["status"]
    require(label in ("coverage", "target"), "solver")
    model = d / (label + ".smv")
    m = read(d / (label + ".smv.map.json"))
    require(
        sha(model) == trial["model"]
        and sha(d / (label + ".smv.map.json")) == trial["mapping"],
        "input",
    )
    text = model.read_text()
    symbols = set(re.findall(r"^  path_class_(\d+) : 0\.\.1;", text, re.M))
    require(
        len(symbols) == len(re.findall(r"^  path_class_\d+ :", text, re.M)),
        "finite domain",
    )
    flags = read(d / (label + ".smv.args.json"))
    require(("--path-value" in flags) == record["symbolic"], "finite flags")
    expected = dict(record["expected"], transfer=record["expected"]["received"])
    selector = []
    if symbols:
        require(
            any(
                note["code"] == "path-equality-domain"
                and '{"blue": 0, "red": 1}' in note["message"]
                for note in m["ir"]["diagnostics"]
            ),
            "lookup",
        )
        inputs = next(j for j in m["ir"]["jobs"] if j["id"] == "produce")["steps"][1][
            "path_inputs"
        ]
        require([s["key"] for s in inputs] in (["x"], ["x", "y"]), "binding order")
        for i in sorted(map(int, symbols)):
            require(
                inputs[i]["kind"] == "Symbolic" and inputs[i]["origin"] == "output",
                "token",
            )
            selector.append(
                f"path_class_{i} = {int(record[inputs[i]['key']] == 'red')}"
            )
    terms = read(d / "sat/row.json")["terms"]
    require(terms == read(d / "backward/row.json")["terms"], "different predicates")
    require(
        terms["initial"] == "TRUE" and terms["transfer"] == "transfer", "coverage terms"
    )
    require((terms.get("l2") == "l2_target") == (label == "target"), "L2 term")
    if selector:
        reg = a.out / "valuation" / kind / key
        condition = " & ".join(selector)
        query = {"initial": "TRUE", "assignment": f"({condition})"}
        query.update(
            {
                q: f"(({condition}) & ({value}))"
                for q, value in terms.items()
                if q != "initial"
            }
        )
        replies = []
        for method in ("sat", "backward"):
            t = reg / method
            if not a.audit:
                t.mkdir(parents=True)
                store(
                    t / "row.json", named.check(t, model, query, method, 32, 90, True)
                )
            recipes.parse(
                (t / "commands").read_text(),
                query.keys(),
                32 if method == "sat" else 0,
                True,
            )
            ans = assess.verify_direct(t, model, query, True)
            require(ans["initial"] == ans["assignment"] == "reach", "vacuous")
            replies.append(ans)
        require(replies[0] == replies[1], "methods")
        answers = replies[0]
    else:
        # Observation does not depend on any class variable. Reuse the already audited answers.
        require(
            trial["sat"] == trial["backward"] and terms.keys() == trial["sat"].keys(),
            "audit",
        )
        answers = trial["sat"]
    wrong = []
    for k, value in answers.items():
        require(value in ("reach", "unreachable"), "unknown")
        if (value == "reach") != expected.get(k, k == "assignment"):
            wrong.append(k)
    return dict(
        selector=selector, answers=answers, mismatch=wrong, model=trial["model"]
    )


def evaluate(a, kind, src, pin):
    path = a.source / src / "plan.json"
    require(sha(path) == pin, "freeze")
    plan = read(path)
    table = read(a.out / "finite" / kind / "results.json")
    require(table["owners"].keys() == plan.keys(), "labels")

    def work(key):
        owner = table["owners"][key]
        return check_case(a, kind, key, plan[key], src, table["rows"][owner], owner)

    with ThreadPoolExecutor(a.workers) as pool:
        rows = dict(zip(plan, pool.map(work, plan), strict=True))
    out = a.out / "valuation" / (kind + ".json")
    if not a.audit:
        store(out, rows)
    require(read(out) == rows, "valuation rows")
    counts = Counter()
    for k, r in rows.items():
        counts["conditions"] += 1
        counts["conditioned"] += bool(r["selector"])
        counts["mismatch_rows"] += bool(r["mismatch"])
        counts["target"] += "l2" in r["answers"]
        counts["l2_reach"] += r["answers"].get("l2") == "reach"
        counts["missed_positive"] += (
            plan[k]["expected"]["l2"] and "l2" not in r["answers"]
        )
        counts["questions"] += len(r["answers"])
    print(kind, dict(counts), flush=True)
    return dict(counts=counts, digest=sha(out))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("source", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=6)
    a = p.parse_args()
    if not a.audit:
        (a.out / "valuation").mkdir()
    report = {
        k: evaluate(a, k, n, pin)
        for k, n, pin in [
            ("grid75", "input75", check.PIN),
            ("extended", "follow", check.FOLLOW),
            ("disjoint", "negative", disjoint.CONTROL),
        ]
    }
    if not a.audit:
        store(a.out / "valuation/summary.json", report)
    require(read(a.out / "valuation/summary.json") == report, "recount")
