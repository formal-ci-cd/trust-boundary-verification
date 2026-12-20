"""Frozen v75 reference alignment and comparisons. Preserve raw and grouped disagreements."""

from collections import Counter, defaultdict
import sys, shutil
from pathlib import Path
from recheck import sha, read, require, V, check, disjoint
from evaluate import emit, old, paired, new

SERIES = [
    ("grid75", "input75", check.PIN),
    ("extended", "follow", check.FOLLOW),
    ("disjoint", "negative", disjoint.CONTROL),
]


def label(a):
    return a.get("l2", "unexpressible")


def report(d, src, binary, mode):
    folder = d / "eval" / mode
    sets = {}
    details = {}
    for name, kind, pin in SERIES:
        plan = src / kind / "plan.json"
        require(sha(plan) == pin, "input")
        target = folder / kind / "plan.json"
        if not target.exists():
            target.parent.mkdir()
            shutil.copyfile(plan, target)
        info = read(folder / name / "compiler.json")
        require(
            info["mode"] == mode
            and info["compiler"] == binary
            and info["adapter"] == sha(V / "v76/compile.py")
            and info["results"] == sha(folder / name / "results.json"),
            "version",
        )
        stats, all_ans = new(folder, kind, name, pin, info["adapter"])
        prior = read(src / name / "results.json")
        frozen = read(V / "v75/summary.json")
        require(
            sha(src / name / "results.json")
            == frozen[
                {"grid75": "base", "extended": "observer", "disjoint": "disjoint"}[name]
            ]["table"],
            "prior table",
        )
        data = read(plan)
        movement = Counter()
        grouped = defaultdict(list)
        comparison = Counter()
        for k, a in all_ans.items():
            prev = prior["rows"][prior["owners"][k]]["sat"]
            if label(prev) != label(a):
                movement[label(prev) + "->" + label(a)] += 1
            r = data[k]
            expect = dict(r["expected"], transfer=r["expected"]["received"])
            # Conditional values sharing one YAML/model are different rows, not independent models.
            identity = (r["sha"], r["symbolic"], r["spec"]["allow"])
            grouped[identity].append((a, expect))
            if "l2" not in a:
                require(
                    a["transfer"] == "unreachable", "candidate absent despite transfer"
                )
        for group in grouped.values():
            ans = group[0][0]
            require(all(ans == v[0] for v in group), "identical flags")
            for term in group[0][1]:
                if term not in ans:
                    comparison["unexpressible"] += 1
                    continue
                comparison["answered"] += 1
                want = any(w[term] for _, w in group)
                if want != (ans[term] == "reach"):
                    comparison["different_terms"] += 1
                    comparison["different/" + term] += 1
        sets[name] = dict(
            status_changes=movement,
            existential=comparison,
            individual=stats["comparison"],
            counts=stats["groups"],
            distinct_smv=stats["distinct_checked_smv"],
            invocations=stats["invocations"],
            solver_answers_per_method=stats["solver_answers_per_method"],
            table=info["results"],
        )
        details[name] = all_ans
    joint = Counter()
    for k, extra in details["extended"].items():
        base = details["grid75"][k]
        require(extra["tail_executed"] == "unreachable", "nonempty tail")
        require(extra.keys() == base.keys() | {"tail_executed"}, "query mismatch")
        joint["conditions"] += 1
        joint["l2_reach"] += label(base) == "reach"
        joint["l2_missing"] += label(base) == "unexpressible"
        joint["answers"] += len(base)
        joint["differences"] += sum(extra[t] != v for t, v in base.items())
    return dict(series=sets, tail_comparison=joint)


def main(d, src, binary):
    before = read(V / "v75/summary.json")
    out = dict(compiler=sha(binary), solver=check.SOLVER, previous=before["binary"])
    for k in ("49", "56"):
        record = old(d, k, sha(binary))
        prior = before["prior" + k]
        for key in ["inputs", "l2", "predicates_per_method"]:
            require(prior[key] == record[key], "previous " + k)
        record["same_answers"] = True
        rows = read(d / ("grid" + k) / "rows.json")
        original = read(src / ("grid" + k) / "rows.json")
        require(
            original.keys() == rows.keys()
            and all(
                v["sat"]["answers"] == original[n]["sat"]["answers"]
                for n, v in rows.items()
            ),
            "old rows",
        )
        out["grid" + k] = record
    out["paired"] = paired(d)
    require(out["paired"]["positive"] == before["pair"]["positive"], "pair counts")
    for mode in ["finite", "open"]:
        out[mode] = report(d, src, sha(binary), mode)
        print(mode, out[mode]["tail_comparison"])
        for k, obj in out[mode]["series"].items():
            print(k, obj["existential"], obj["status_changes"])
    tab = read(d / "eval/valuation/summary.json")
    for k, g in tab.items():
        require(sha(d / "eval/valuation" / (k + ".json")) == g["digest"], "valuation")
    out["valuation"] = tab
    emit(d / "summary.json", out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
