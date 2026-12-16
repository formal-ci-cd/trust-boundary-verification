"""Self-compose two schedules that exchange just the save and restore transitions."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from cohorts import convert
from study import check, read, sha, solve

PIN = "e53471574a6d64d0ad3374db27ee5c390166de798e8f60d0d3688b6ca3d756d2"
SUCCESS = "v73756363657373"


def pcs(text):
    return {
        int(j): [
            v.strip()
            for v in domain.split(",")
            if v.strip() not in {"done", "failed", "skipped", "cancelled"}
        ]
        for j, domain in re.findall(r"^  pc_j(\d+) : \{([^}]+)\};", text, re.MULTILINE)
    }


def plan(m, text, obj, j, k, ancestors):
    p = obj["job"]
    check(p != j and obj["cache"], "independent endpoints")
    events = sorted(
        {o["step"] for o in m["objects"] if o.get("job") == p and o["post"]}, reverse=True
    )
    commit = "post" + str(events.index(obj["step"])) if obj["post"] else "s" + str(obj["step"])
    restore = "s" + str(k)
    dom = pcs(text)
    prefix = (
        [a for a in ancestors for _ in dom[a]]
        + [p] * dom[p].index(commit)
        + [j] * dom[j].index(restore)
    )
    receipts = [
        r["received"]
        for r in m.get("object_receipts", [])
        if r["job"] == j and r["step"] == k and r["object"] == obj["id"]
    ]
    check(len(receipts) <= 1, "multiple labels")
    return {
        "owner": p,
        "reader": j,
        "source": obj["id"],
        "commit": commit,
        "restore": restore,
        "saved": f"outcome_j{p}_s{obj['step']}",
        "observed": f"outcome_j{j}_s{k}",
        "receipt": receipts[0] if receipts else "FALSE",
        "hit": f"cache_hit_j{j}_s{k}",
        "prefix": prefix,
    }


def compose(text, info):
    header, rest = text.split("\nFROZENVAR\n")
    frozen, rest = rest.split("\nIVAR\n")
    inputs, logic = rest.split("\nVAR\n", 1)
    constants = header.split("CONSTANTS ")[1].strip()
    check(constants.endswith(";") and header.count("MODULE ") == 1, "header")
    declarations = dict(re.findall(r"^  (\w+) : ([^;]+);$", inputs, re.MULTILINE))
    check(len(declarations) == len(inputs.splitlines()), "declarations")
    local = [k for k in declarations if k == "actor" or k.startswith(("choice_j", "cache_max_"))]
    common = [k for k in declarations if k not in local]
    globals_ = re.findall(r"^  (\w+) : ", frozen, re.MULTILINE)
    check(len(globals_) == len(frozen.splitlines()) and "actor" in local, "shared")
    params = ", ".join(globals_ + common)

    def decl(keys):
        return "".join(f"  {k} : {declarations[k]};\n" for k in keys)

    kept = "\n".join(line for line in logic.splitlines() if not line.startswith("CTLSPEC ")) + "\n"
    check("CTLSPEC" not in kept and "\nMODULE " not in kept and "init(" in kept, "logic")
    # Operational choices are common, fixed for the duration. Cache selection
    # and maximum-epoch auxiliaries can depend on the current inventory.
    left, right = info["owner"], info["reader"]
    pre = info["prefix"]
    d = len(pre)
    end = d + 2

    def sched(w, order):
        choices = " ".join(f"mark = {i} : {job + 1};" for i, job in enumerate(pre + order))
        return f"TRANS {w}.actor = case {choices} TRUE : 0; esac\n"

    obj = info["source"]
    rec = info["receipt"]
    success = info["observed"]
    hit = info["hit"]
    check("  " + hit + " :" in kept, "no cache observation")
    top = "MODULE main\nCONSTANTS " + constants + "\nFROZENVAR\n" + frozen + "\n" + decl(common)
    advance = " ".join(f"mark = {n} : {n + 1};" for n in range(end))
    top += f"""VAR
  a : system_a({params});
  b : system_a({params});
  mark : 0..{end};
  ready : boolean;
ASSIGN
  init(mark) := 0;
  next(mark) := case {advance} TRUE : mark; esac;
  init(ready) := FALSE;
  next(ready) := ready | (mark = {d} & a.pc_j{left} = {info["commit"]} & a.pc_j{right} = {info["restore"]} & b.pc_j{left} = {info["commit"]} & b.pc_j{right} = {info["restore"]} & !a.{obj} & !b.{obj});
TRANS operation_success & cancel_job = 0
"""
    top += sched("a", [left, right]) + sched("b", [right, left])
    top += "".join(f"TRANS mark < {d} -> a.{k} = b.{k}\n" for k in local if k != "actor")

    def seen(w):
        return w + "." + rec if rec != "FALSE" else "FALSE"

    complete = " & ".join(
        f"{w}.{v} = {SUCCESS}" for w in ("a", "b") for v in (success, info["saved"])
    )
    prefix = f"mark = {end} & ready & a.{obj} & b.{obj} & " + complete
    change = f"test_both & {seen('a')} & !{seen('b')}"
    reverse = f"test_both & !{seen('a')} & {seen('b')}"
    exact = f"test_change & a.{hit} = v74727565 & b.{hit} = v"
    q = {"both": prefix, "change": change, "reverse": reverse, "hit": exact}
    top += "DEFINE\n" + "".join(f"  test_{k} := {v};\n" for k, v in q.items())
    return top + "MODULE system_a(" + params + ")\nIVAR\n" + decl(local) + "VAR\n" + kept, list(q)


def controls(binary, design, out):
    check(sha(design) == PIN, "fixture")
    out.mkdir()
    summary = []
    for key, row in read(design).items():
        d = out / key
        d.mkdir()
        (d / "input.yml").write_text(row["yaml"])
        (d / "opts.json").write_text(
            json.dumps(
                {
                    "cache_inventory_complete": True,
                    "operation_outcome": True,
                    "runs": [
                        {
                            "run": "run0",
                            "event": "push",
                            "base_branch": "main",
                            "default_branch": "main",
                        }
                    ],
                }
            )
        )
        _run, m = convert(binary, d, ["input.yml", "--scenario", "opts.json"], True)
        check(m is not None, "fixture compile")
        raw = (d / "observed.smv").read_text()
        names = {job["id"]: i for i, job in enumerate(m["ir"]["jobs"])}
        [obj] = m["objects"]
        info = plan(m, raw, obj, names["reader"], 0, [names["base"]] if row["shared"] else [])
        text, keys = compose(raw, info)
        (d / "test.smv").write_text(text)
        data = {"key": key, "info": info, "model": sha(d / "test.smv")}
        for method in ("bdd", "sat"):
            rec = solve(d, method, keys)
            data[method] = rec
            if rec.get("answers") != row["expect"]:
                print(key, method, rec.get("error", rec.get("answers")), row["expect"], flush=True)
                if rec.get("answers") is None:
                    raise ValueError("incomplete")
        summary.append(data)
        (d / "summary.json").write_text(json.dumps(data, indent=2))
    print(
        Counter(
            (
                r["bdd"]["answers"] == r["sat"]["answers"],
                r["bdd"]["answers"] == read(design)[r["key"]]["expect"],
            )
            for r in summary
        )
    )


if __name__ == "__main__":
    controls(Path(sys.argv[1]).resolve(), *map(Path, sys.argv[2:]))
