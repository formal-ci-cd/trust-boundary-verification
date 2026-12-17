"""Supplement unresolved receipt checks with prefix witnesses, and absence with induction."""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))

import assess
import named
import prefix
import recipes
import strengthen
from cohort import digest, read, require, write


def supplement(a, k, c):
    out = a.dest / k
    src = a.input / "typed" / k
    model = src / "model.smv"
    code = model.read_text()
    m = read(src / "model.smv.map.json")
    q = named.questions(c, m)
    v, _ = strengthen.stronger(m, "free", "live")
    # Prove the auxiliary condition and both target conditions simultaneously.
    queries = {
        "initial": "TRUE",
        "combined": f"({v['strengthened']} | {q['choice']} | {q['decline']})",
    }
    term = {"receipt": q["receipt"]}
    depth, order = prefix.schedules(m, code, c)[0]
    if not a.audit:
        out.mkdir()
        row = named.check(out, model, queries, "sat", 6, 300)
        write(out / "row.json", row)
        (out / "prefix.smv").write_text(prefix.compose(code, term, order))
        cmd = out / "request"
        cmd.write_text(prefix.request(term, depth))
        log = out / "witness.log"
        row = named.run_process(["NuSMV", "-int"], out, log, cmd, 300)
        row.update(
            base=digest(model), model=digest(out / "prefix.smv"), commands=digest(cmd)
        )
        write(out / "witness.json", row)
    recipes.parse((out / "commands").read_text(), queries.keys(), 6, False)
    result = assess.verify_direct(out, model, queries, True)
    row = read(out / "witness.json")
    require(
        row["base"] == digest(model)
        and row["model"] == digest(out / "prefix.smv")
        and row["commands"] == digest(out / "request")
        and row["log"] == digest(out / "witness.log"),
        "witness drift",
    )
    require(
        (out / "prefix.smv").read_text() == prefix.compose(code, term, order)
        and (out / "request").read_text() == prefix.request(term, depth),
        "schedule",
    )
    hit = prefix.decode(
        (out / "witness.log").read_text(errors="replace"),
        term,
        depth,
        not row["exit"] and not row["timeout"],
    )["receipt"]
    ret = {}
    if hit is not None:
        ret["receipt"] = "reach"
    if result["combined"] == "unreachable":
        ret.update(choice="unreachable", decline="unreachable")
    print(k, hit, result["combined"], flush=True)
    return ret


def main(a):
    rows = read(a.input / "records.json")
    plan = read(a.input / "plan.json")
    require(set(rows) == set(plan) and len(rows) == 21, "membership")
    if not a.audit:
        a.dest.mkdir()
    changes = Counter()
    count = 0
    for k, r in rows.items():
        prev = r["type_only"]
        if "unknown" in prev.values():
            count += 1
            for name, value in supplement(a, k, plan[k]).items():
                require(prev[name] in ["unknown", value], "conflict")
                prev[name] = value
        for item, x in prev.items():
            changes[item + "_" + x + "_" + r["both"][item]] += 1
    summary = {"cases": len(rows), "retries": count, "changes": dict(changes)}
    if not a.audit:
        write(a.dest / "records.json", rows)
        write(a.dest / "summary.json", summary)
    require(
        rows == read(a.dest / "records.json")
        and summary == read(a.dest / "summary.json"),
        "drift",
    )
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("input", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
