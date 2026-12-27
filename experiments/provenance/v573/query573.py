"""Conditional reachability on an existing, trusted pair.smv; no transition edits."""

import argparse
import re
import shutil
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v554"), str(V / "v531")]
from check531 import ands, atom
from check554 import verify
from observe531 import digest, encode, need, read_file


def inspect(m, spec):
    need(
        isinstance(spec, dict) and spec.keys() == {"target", "columns", "patterns"},
        "contract keys",
    )
    jobs = m["ir"]["jobs"]
    need(
        [x["run"] for x in jobs] == [0, 1]
        and len(m["objects"]) == len(m["object_receipts"]) == 1,
        "one sender, receiver, object and receipt required",
    )
    obj = m["objects"][0]
    receipt = m["object_receipts"][0]
    step = obj["step"] - 1
    need(
        not obj["cache"]
        and obj["job"] == 0
        and step >= 0
        and receipt["object"] == obj["id"]
        and receipt["job"] == 1,
        "object ownership",
    )
    gen, save = jobs[0]["steps"][step : step + 2]
    need(
        len(gen["operations"]) == len(save["operations"]) == 1
        and gen["operations"][0]["kind"] in ("Opaque", "Program")
        and save["operations"][0]["kind"] == "Upload",
        "generator immediately before upload",
    )
    target = spec["target"]
    if target == "boundary":
        need(
            m["properties"].get("no_pr_artifact_boundary")
            == "AG !pr_artifact_boundary",
            "B unavailable",
        )
        goal = "pr_artifact_boundary"
    else:
        need(
            target == "receipt"
            and re.fullmatch(r"object_receipt_[0-9]+", receipt["received"]),
            "unsupported target",
        )
        goal = receipt["received"]
    cols = spec["columns"]
    need(isinstance(cols, list) and cols, "columns")
    symbols = []
    for col in cols:
        need(isinstance(col, str), "column type")
        if col.startswith("/workspace/"):
            name = "file_j0_" + atom(col)
        else:
            need(
                re.fullmatch(r"artifact_other_j0_[0-9]+", col),
                "only sender files or residuals",
            )
            name = col
        var = m["variables"].get(name, {})
        need(
            var.get("kind") == "VAR"
            and var.get("domain") == "boolean"
            and var.get("source") == (col if name != col else obj["path"]),
            "untracked file or wrong residual",
        )
        symbols.append(name)
    need(len(set(symbols)) == len(cols), "duplicate column")
    rows = spec["patterns"]
    need(
        isinstance(rows, list)
        and rows
        and all(
            isinstance(x, str) and len(x) == len(cols) and set(x) <= {"0", "1"}
            for x in rows
        )
        and len(set(rows)) == len(rows),
        "patterns",
    )
    return step, goal, symbols


def specs(m, spec):
    step, goal, symbols = inspect(m, spec)
    frontier = "q573pre"
    defs = {
        "q573fin": ands(
            [f"pc_j{j} in {{done,failed,skipped,cancelled}}" for j in (0, 1)]
        ),
        frontier: f"(pc_j0 = s{step + 1} & outcome_j0_s{step} = {atom('success')})",
    }
    keys = {"free": frontier}
    for i, row in enumerate(spec["patterns"]):
        name = f"q573row{i}"
        keys[row] = name
        defs[name] = ands(
            [
                frontier,
                *[
                    ("!" if bit == "0" else "") + s
                    for bit, s in zip(row, symbols, strict=True)
                ],
            ]
        )
    defs["q573union"] = "(" + " | ".join(keys[x] for x in spec["patterns"]) + ")"
    keys["union"] = "q573union"
    q = {
        "init": "FALSE",
        "raw": "AG !" + goal,
        "premature": f"AG !({frontier} & {goal})",
    }
    for k, p in keys.items():
        q[k + "_exists"] = f"AG !{p}"
        q[k + "_blocked"] = f"AG !({p} & !(EF q573fin))"
        q[k + "_stuck"] = f"AG !({p} & EF !(EF q573fin))"
        q[k + "_goal"] = f"AG !({p} & EF {goal})"
        q[k + "_positive"] = f"AG !({p} & EF (q573fin & {goal}))"
        q[k + "_negative"] = f"AG !({p} & EF (q573fin & !{goal}))"
    extra = "DEFINE\n" + "".join(f"  {k} := {v};\n" for k, v in defs.items())
    extra += "".join(f"CTLSPEC NAME q573_{k} := {v};\n" for k, v in q.items())
    return goal, q, extra.encode()


def summarize(spec, reach):
    need(not reach["premature"] and reach["init"], "invalid observation point")
    fields = ("exists", "blocked", "stuck", "goal", "positive", "negative")

    def extract(key):
        return {f: reach[key + "_" + f] for f in fields}

    rows = {p: extract(p) for p in spec["patterns"]}
    free, union = extract("free"), extract("union")
    for f in fields:
        need(
            union[f] == any(r[f] for r in rows.values()) and (not union[f] or free[f]),
            "union inconsistency",
        )
    need(not free["goal"] or reach["raw"], "global reach inconsistent")
    missing = [p for p, r in rows.items() if not r["exists"]]
    stuck = [p for p, r in rows.items() if r["stuck"]]
    for r in [*rows.values(), free, union]:
        need(
            r["exists"] == (r["blocked"] or r["positive"] or r["negative"]),
            "inconsistent terminal coverage",
        )
        need(
            (not r["blocked"] or r["stuck"])
            and (not r["positive"] or r["goal"])
            and (r["exists"] or not (r["goal"] or r["stuck"])),
            "inconsistent query",
        )
    return {
        "unconditional_reach": reach["raw"],
        "generated": free,
        "rows": rows,
        "union": union,
        "missing": missing,
        "stuck": stuck,
        "conditional_reach": None if missing or stuck else union["goal"],
    }


def query(model, spec, out):
    raw = model.read_bytes()
    path = Path(str(model) + ".map.json")
    goal, q, extra = specs(read_file(path), spec)
    if goal == "pr_artifact_boundary":
        need(
            b"CTLSPEC NAME no_pr_artifact_boundary := AG !pr_artifact_boundary;" in raw,
            "missing original property",
        )
    solver = Path(shutil.which("NuSMV")).resolve()
    out.mkdir()
    probe, values = verify(solver, out, raw, extra, "conditional")
    need(len(values) == len(q) and values.keys() == set(q.values()), "answers")
    answer = summarize(spec, {k: not values[v] for k, v in q.items()})
    result = {
        "model": digest(raw),
        "probe": probe,
        "solver": digest(solver.read_bytes()),
        "contract": spec,
        "goal": goal,
        **answer,
    }
    (out / "result.json").write_bytes(encode(result))
    return result


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("model", type=Path)
    a.add_argument("contract", type=Path)
    a.add_argument("out", type=Path)
    args = a.parse_args()
    res = query(args.model, read_file(args.contract), args.out)
    print(encode(res).decode())
    if res["conditional_reach"] is None:
        sys.exit(2)
