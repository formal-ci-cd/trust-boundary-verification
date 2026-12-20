"""Test a sufficient proof split, including a deliberately over-broad observation."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import argparse, sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v93"))
from longpr import SYMBOLS, require, read, digest, emit, design, check_solver
from receipt77 import recipes, named, assess


def main(a):
    d = a.root
    s = a.source
    check_solver()
    plan = {k: r for k, (f, r) in design()}
    require(
        digest(s / "plan.json")
        == "424c724eb5f45fa9a4787d189c8812b3a9451b14936e585bd10eee67c183d8bf"
        and plan == read(s / "plan.json"),
        "cohort",
    )
    models = read(s / "models/rows.json")
    require(models.keys() == plan.keys(), "models")
    if not a.audit:
        d.mkdir()

    def one(k):
        info = plan[k]
        m = s / "models" / k / "pair.smv"
        require(digest(m) == models[k]["model"], "original")
        match = SYMBOLS[info["mode"]]
        terms = dict(
            initial="TRUE",
            context="pr_placement_context",
            outside=f"({match} & !pr_placement_context)",
            control="(run_pair_placement & !pr_placement_context)",
        )
        out = d / k
        if not a.audit:
            out.mkdir()
            emit(out / "row.json", named.check(out, m, terms, "sat", 8, 180, True))
        rec = read(out / "row.json")
        require(
            rec["terms"] == terms and digest(out / "commands") == rec["commands"],
            "queries",
        )
        recipes.parse((out / "commands").read_text(), terms.keys(), 8, True)
        answers = assess.verify_direct(out, m, terms, True)
        require(answers["initial"] == "reach", "nonempty")
        ok = answers["context"] == answers["outside"] == "unreachable"
        wrong = answers["context"] == answers["control"] == "unreachable"
        require(
            not wrong and (not ok or info["expected"] == "unreachable"), "invalid lemma"
        )
        return dict(
            answers=answers,
            proves=ok,
            wrong=wrong,
            ms=rec["elapsed_ms"],
            log=rec["log"],
        )

    with ThreadPoolExecutor(6) as pool:
        results = dict(zip(plan, pool.map(one, plan), strict=True))
    emit(d / "rows.json", results)
    groups = {}
    for key in sorted(set(p["group"] for p in plan.values())):
        g = [v for k, v in results.items() if plan[k]["group"] == key]
        groups[key] = dict(
            total=len(g),
            proof=sum(x["proves"] for x in g),
            wrong=sum(x["wrong"] for x in g),
            queries={
                term: Counter(x["answers"][term] for x in g) for term in g[0]["answers"]
            },
        )
    emit(
        d / "summary.json",
        dict(
            plan=digest(s / "plan.json"),
            models=digest(s / "models/rows.json"),
            results=digest(d / "rows.json"),
            groups=groups,
        ),
    )
    print([(k, v["proof"], v["wrong"]) for k, v in groups.items()])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
