"""Prove impossibility of two terminal outcomes after a first auxiliary save."""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v214"))
from proof214 import (
    evaluate,
    jobs,
    larger,
    named,
    plan,
    prompt,
    read,
    record,
    require,
    sha,
)


def extension(meta, source):
    require("late215" not in source, "fresh symbols")
    target, a, b, reader, obj, _ = jobs(meta)

    def oid(j):
        [o] = [v["id"] for v in meta["objects"] if v["job"] == j and v["step"] == 1]
        return o

    left, right = oid(a), oid(b)

    def pc(i):
        return f"pc_j{i}"

    clauses = [
        "fork_r0",
        "workflow_present_r1",
        f"(aux_later -> ({left} | {right}))",
        f"(late215_a -> {left})",
        f"(late215_b -> {right})",
        f"({left} -> !aux_yes)",
        f"({right} -> !aux_no)",
        f"!({left} & {right})",
        f"({left} <-> ({pc(a)} = done))",
        f"(({pc(a)} = failed) -> {right})",
        f"({right} -> ({pc(b)} = done))",
        f"(({pc(b)} = done) -> ({left} | {right}))",
        f"({obj} <-> ({pc(target)} = done))",
        f"({obj} -> {obj}_untrusted)",
        f"(pr_object_restored <-> ({pc(reader)} = done))",
        f"(({pc(reader)} in {{s0,done}}) -> ({pc(a)} = failed & {obj}))",
        f"(({pc(reader)} = skipped) -> {left})",
    ]
    for i, j in enumerate(meta["ir"]["jobs"]):
        clauses.append(f"!cancelled_j{i}")
        if i == a:
            clauses.append(f"(had_failure_j{i} <-> ({pc(i)} = failed))")
        else:
            clauses.extend([f"!had_failure_j{i}", f"{pc(i)} != failed"])
        if i != reader:
            clauses.append(f"({pc(i)} in {{waiting,s0,s1,done,failed}})")
        else:
            clauses.append(f"({pc(i)} in {{waiting,s0,done,skipped}})")
        if i in (target, a, b):
            file = f"file_j{i}_v" + b"/workspace/note.txt".hex()
            require(file in meta["variables"], "file binding")
            clauses.append(f"(({pc(i)} = s1) -> {file})")
    extra = f"""VAR
  late215_a : boolean;
  late215_b : boolean;
ASSIGN
  init(late215_a) := FALSE;
  init(late215_b) := FALSE;
  next(late215_a) := {left};
  next(late215_b) := {right};
DEFINE
  late215_goal := ({" & ".join("(" + v + ")" for v in clauses)});
"""
    return source + extra, clauses


def one(base, root, k, r, audit):
    src = base / k
    wd = root / k
    if not audit:
        wd.mkdir()
    m = read(src / "pair.smv.map.json")
    source = (src / "queries.smv").read_bytes()
    require(sha(source) == r["queries"] and "skip" in r, "nonempty")
    model, clauses = extension(m, source.decode())
    cmd = prompt(["late215_goal"])
    f = wd / "queries.smv"
    q = wd / "goal.cmd"
    l = wd / "proof.log"
    rc = wd / "rc.json"
    if not audit:
        f.write_text(model)
        q.write_bytes(cmd)
        record(rc, named.run_process(["NuSMV", "-int"], wd, l, q, 120), False)
    meta = read(rc)
    require(
        f.read_bytes() == model.encode()
        and q.read_bytes() == cmd
        and sha(l.read_bytes()) == meta["log"],
        "replay",
    )
    answer = {
        "original": r["queries"],
        "extension": sha(f.read_bytes()),
        "clauses": len(clauses),
        "ms": meta["elapsed_ms"],
        "rss": meta["rss_bytes"],
    }
    try:
        require(meta["exit"] == 0 and not meta["timeout"], "process")
        [answer["induction"]] = evaluate(l.read_text(), ["late215_goal"])
    except (ValueError, KeyError) as e:
        answer["unknown"] = repr(e)
    return answer


def main(src, d, audit, pilot):
    rows = read(src / "results.json")
    require(rows.keys() == (plan() | larger()).keys(), "population")
    if pilot:
        rows = {k: r for k, r in rows.items() if k.startswith("03-")}
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        out = dict(
            zip(
                rows,
                pool.map(lambda kv: one(src, d, *kv, audit), rows.items()),
                strict=True,
            )
        )
    record(d / "results.json", out, audit)
    print(
        len(out),
        [
            (k, r.get("unknown", r.get("induction")))
            for k, r in out.items()
            if r.get("induction")
            != ("proved" if k.endswith("-same") else "inconclusive")
        ][:3],
    )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
