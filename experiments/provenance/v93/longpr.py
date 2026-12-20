"""External PR placement in the fixed two-job length family. No workflow execution."""

from pathlib import Path
from itertools import product
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from xml.etree import ElementTree as ET
import sys, time, argparse

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v92"), str(V / "v87")]
from joint import (
    SYMBOLS,
    safety,
    sha,
    read,
    emit,
    check_solver,
    require,
    digest,
    fixture,
    build,
)
from study87 import bounded

BIN = "7fab76c98c0ad96a4b7bd6cc794c2f7cbf25623373cd473cd46c3538ac6d5e5c"
N = (3, 12, 30, 60, 100, 144, 180, 216, 252)


def design():
    groups = {
        "external": ("artifact", "fork", "write", True),
        "read": ("artifact", "fork", "read", True),
        "internal": ("artifact", "internal", "write", True),
        "branch": ("artifact", "main", "write", True),
        "disabled": ("artifact", "fork", "write", False),
        "cache": ("cache", "fork", "write", True),
    }
    for n, pos, group in product(N, ("source", "reader"), groups):
        medium, origin, perm, receive = groups[group]
        x = dict(
            medium=medium,
            origin=origin,
            permission=perm,
            receive=receive,
            label="amber",
            create=True,
            save=True,
            enabled=True,
            after="delete",
        )
        data = fixture(x)
        name = pos + ".yml"
        data[name] = data[name].replace(
            b"    steps:\n",
            b"    steps:\n" + b"      - run: echo tick > scratch.txt\n" * n,
        )
        for mode in SYMBOLS:
            claim = group == "external" or (group == "read" and mode == "any")
            yield (
                f"{n:03d}-{pos}-{group}-{mode}",
                (
                    data,
                    dict(
                        n=n,
                        pos=pos,
                        group=group,
                        mode=mode,
                        files={k: sha(v) for k, v in data.items()},
                        expected="reach" if claim else "unreachable",
                    ),
                ),
            )


def valid_xml(d, doc, sym):
    [p] = doc["run_pair"]["placements"]
    [member] = doc["members"]
    [receipt] = doc["member_receipts"]
    last = None
    for _, node in ET.iterparse(d / "trace.xml"):
        if node.tag == "node":
            last = {v.get("variable"): v.text for v in node.find("state")}
            node.clear()
    terms = [
        p["pr_placed"],
        member["origin"],
        receipt["untrusted"],
        "fork_r0",
        "pr_placement_context",
        sym,
    ]
    if sym == SYMBOLS["contents-write"]:
        terms.append(receipt["scoped_write"]["contents"])
    return all(last.get(k) == "TRUE" for k in terms)


def main(a):
    b = a.binary.resolve()
    require(digest(b) == BIN, "binary")
    check_solver()
    d = a.root
    inputs = dict(design())
    plan = {k: r for k, (f, r) in inputs.items()}
    if a.stage == "freeze":
        d.mkdir()
        emit(d / "plan.json", plan)
        print(digest(d / "plan.json"))
        return
    require(read(d / "plan.json") == plan and digest(d / "plan.json") == a.pin, "pin")
    prefix = "pilot-" if a.small else ""
    out = d / (prefix + a.stage)
    src = d / (prefix + "models")
    if not a.audit:
        out.mkdir()
    keys = sorted(
        [k for k in plan if not a.small or plan[k]["n"] == 12],
        key=lambda k: -plan[k]["n"],
    )
    models = read(src / "rows.json") if a.stage != "models" else {}

    def work(k):
        data, r = inputs[k]
        m = src / k / "pair.smv"
        mapping = m.with_suffix(".smv.map.json")
        x = out / k
        sym = SYMBOLS[r["mode"]]
        if a.stage == "models":
            doc = build(
                b,
                x,
                data,
                a.audit,
                ["--step-limit", "254", "--trace-pr-placement", r["mode"]],
            )
            require(
                isinstance(doc, dict)
                and doc["primary_property"] == "no_" + sym
                and doc["properties"]["no_" + sym] == "AG !" + sym,
                "property",
            )
            require(
                [len(j["steps"]) for j in doc["ir"]["jobs"]]
                == [2 + (r["n"] if p == r["pos"] else 0) for p in ("source", "reader")],
                "steps",
            )
            return dict(model=digest(m), mapping=digest(mapping))
        require(
            digest(m) == models[k]["model"] and digest(mapping) == models[k]["mapping"],
            "archive",
        )
        if not a.audit:
            x.mkdir()
        sat = a.stage == "combined"
        ans = safety(
            b,
            m,
            x / "direct",
            "sat" if sat else "bdd",
            sym,
            300 if sat else 10800,
            a.audit,
            8,
        )
        if sat and ans["reason"] in ("timeout", "inconclusive"):
            require(ans["answer"] == "unknown", "status")
            doc = read(mapping)
            extra = bounded(m, doc, x, a.audit)
            ans["extra"] = extra
            if extra["answer"] == "reach":
                ans["joint"] = valid_xml(x, doc, sym)
                if ans["joint"]:
                    ans["answer"] = "reach"
        ans["expected"] = r["expected"]
        emit(x / "result.json", ans)
        return ans

    answers = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {pool.submit(work, k): k for k in keys}
        for i, f in enumerate(as_completed(jobs), 1):
            answers[jobs[f]] = f.result()
            if i % 6 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(x.get("answer") for x in answers.values()),
                    flush=True,
                )
    emit(out / "rows.json", answers)
    print(Counter((r.get("expected"), r.get("answer")) for r in answers.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("stage", choices=["freeze", "models", "combined", "bdd"])
    p.add_argument("--pin")
    p.add_argument("--small", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=12)
    main(p.parse_args())
