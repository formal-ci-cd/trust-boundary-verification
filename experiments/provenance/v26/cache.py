"""Validate temporal placement of a residual cache witness. Archived neutral data only."""

import argparse
import re
import sys
from itertools import zip_longest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v24"))
import windows as w
from windows import digest, read, require, write


def compile_model(a, k):
    old = a.prior / k
    d = a.dest / k
    if not a.audit:
        row = w.compile_one(
            a.binary.resolve(),
            d.parent,
            old / "input.yml",
            d.name,
            ["--trace-cache-residuals"],
        )
        write(d / "compile.json", row)
    row = read(d / "compile.json")
    require(
        row["flat"]
        and row["input"] == digest(old / "input.yml") == digest(d / "input.yml")
        and row["model"] == digest(d / "model.smv")
        and row["mapping"] == digest(d / "model.smv.map.json"),
        "compile",
    )
    source = (old / "model.smv").read_text()
    model = (d / "model.smv").read_text()
    require("cache_residual_" not in source, "collision")
    # A guarded assignment may only mention the original variables on its RHS.
    # Remove complete updates to new flags, and nothing in other updates.
    core = re.sub(
        r"^  next\(cache_residual_\w+\) := case\n(?:    [^\n]*\n)+  esac;\n",
        "",
        model,
        flags=re.MULTILINE,
    )
    core = re.sub(
        r"^(?:  cache_residual_\w+ :|  init\(cache_residual_\w+\) :=|CTLSPEC NAME no_cache_residual_\w+ :=)[^\n]*\n",
        "",
        core,
        flags=re.MULTILINE,
    )
    require(core == source, "changed prior model")
    dom = w.variables(model)
    base = w.variables(source)
    extra = dom["state"] - base["state"]
    require(
        dom["input"] == base["input"]
        and all(x.startswith("cache_residual_") for x in extra)
        and base["state"] <= dom["state"],
        "domains",
    )
    m = read(d / "model.smv.map.json")
    return model, dom, m, extra


def witness_flags(code, obj):
    block = code.split("next(" + obj + ") := case")[1].split("esac;")[0]
    [guard] = re.findall(r"cache_save_guard_\d+", block)
    term = code.split("  " + guard + " := ")[1].split(";")[0]
    flags = set(re.findall(r"cache_other_j\d+_\d+", term))
    require(flags, "no witness input")
    return flags


def intervene(old, depth, extra, fill):
    # Fill auxiliary latches only in the prefix. NuSMV still validates every update.
    prior = None
    snapshot = dict.fromkeys(sorted(extra), "FALSE")
    by_object = {
        name.removeprefix("cache_residual_saved_"): name
        for name in snapshot
        if name.startswith("cache_residual_saved_")
    }
    guards = {obj: witness_flags(fill, obj) for obj in by_object} if fill else {}

    for i, (tag, n, v) in enumerate(w.transitions.xml(old / "probe.xml")):
        if fill and tag == "state" and i < 2 * depth:
            require(
                all(
                    value == "FALSE"
                    for key, value in v.items()
                    if key.startswith("receipt_window_")
                ),
                "prior window",
            )
            if prior is not None:
                for obj, symbol in by_object.items():
                    if prior[obj] == "FALSE" and v[obj] == "TRUE":
                        snapshot[symbol] = str(
                            any(prior[x] == "TRUE" for x in guards[obj])
                        ).upper()
            else:
                require(all(v[x] == "FALSE" for x in by_object), "initial source")
            v.update(snapshot)
            prior = v
        if i == 2 * depth:
            v.update(
                {
                    "cache_residual_" + name: value
                    for name, value in v.items()
                    if name.startswith("receipt_window_")
                    and "cache_residual_" + name in extra
                }
            )
        yield tag, n, v


def trial(a, k, r, info, side):
    code, dom, m, extra = info
    src = a.dest / k
    old = a.prior / k / side
    d = src / side
    depth = r["executed_at"]
    require(read(old / "run.json")["xml"] == digest(old / "probe.xml"), "v24")
    if not a.audit:
        d.mkdir()
        (d / "model.smv").symlink_to((src / "model.smv").resolve())
        w.save_trace(
            d / "probe.xml",
            intervene(old, depth, extra, code if a.complete_prefix else None),
            depth,
        )
        (d / "commands").write_text(w.CMD)
        row = w.named.run_process(
            ["NuSMV", "-int"], d, d / "result.log", d / "commands", a.timeout
        )
        row.update(xml=digest(d / "probe.xml"), model=digest(d / "model.smv"))
        write(d / "run.json", row)
    row = read(d / "run.json")
    require(
        row["exit"] == 0
        and not row["timeout"]
        and row["model"] == digest(src / "model.smv") == digest(d / "model.smv")
        and row["xml"] == digest(d / "probe.xml")
        and row["log"] == digest(d / "result.log")
        and (d / "commands").read_text() == w.CMD,
        "evidence",
    )
    verified = w.check.parse(
        (d / "result.log").read_text(errors="replace"), depth, False
    )
    states = []
    for query, submitted, actual in zip_longest(
        intervene(old, depth, extra, code if a.complete_prefix else None),
        w.transitions.xml(d / "probe.xml"),
        w.full(verified, dom, depth),
    ):
        require(
            query == submitted and query is not None and actual[:2] == query[:2],
            "probe",
        )
        require(all(actual[2][f] == y for f, y in query[2].items()), "fixed input")
        if query[0] == "state":
            states.append(actual[2])
        elif query[1] == depth + 1:
            require(
                actual[2]["actor"] == str(r["job"] + 1)
                and actual[2][f"may_read_j{r['job']}"] == str(side == "allow").upper(),
                "last input",
            )
    require(len(states) == depth + 1, "length")
    recv = r["received_at"]
    [event] = [
        v
        for v in m["object_receipts"]
        if v["job"] == r["job"]
        and v["step"] == r["received"]
        and states[recv][v["received"]] == "TRUE"
    ]
    obj = event["object"]
    require(states[recv - 1][event["received"]] == "FALSE", "early")
    saved = "cache_residual_saved_" + obj
    pos = next(i for i, s in enumerate(states) if s[obj] == "TRUE")
    require(0 < pos < recv < depth, "order")
    require(
        all(s[saved] == s[obj] == str(i >= pos).upper() for i, s in enumerate(states)),
        "snapshot",
    )
    # The input flag is identified from the actual save guard, independently of the new latch.
    block = code.split("next(" + obj + ") := case")[1].split("esac;")[0]
    [guard] = re.findall(r"cache_save_guard_\d+", block)
    source = code.split("  " + guard + " := ")[1].split(";")[0]
    flags = set(re.findall(r"cache_other_j\d+_\d+", source))
    require(
        flags and any(states[pos - 1][f] == "TRUE" for f in flags), "no active residual"
    )
    require(
        states[-1][f"outcome_j{r['job']}_s{r['use_step']}"] == w.transitions.SUCCESS,
        "step",
    )
    for i in range(r["received"] + 1, r["use_step"]):
        require(states[-2][f"outcome_j{r['job']}_s{i}"] == "v736b6970706564", "gap")
    direct = r["received"] + 1 == r["use_step"]
    for mode, ok in [("skip_only", True), ("adjacent", direct)]:
        for direction in ["allow", "deny"]:
            flag = f"cache_residual_receipt_window_{mode}_{direction}"
            require(
                all(s.get(flag, "FALSE") == "FALSE" for s in states[:-1]),
                "early access",
            )
            require(
                states[-1].get(flag, "FALSE") == str(ok and side == direction).upper(),
                "choice",
            )
    return {
        "saved_at": pos,
        "received_at": recv,
        "executed_at": depth,
        "adjacent": direct,
        "regions": len(flags),
    }


def main(a):
    keys = {
        "free/" + row["key"]
        for row in read(a.root / "cohort/records.json")
        if row.get("media") == "C"
    }
    tasks = {k: r for k, r in w.design(a.root).items() if k in keys}
    require(len(tasks) == 8, "count")
    if not a.audit:
        a.dest.mkdir()
        (a.dest / "free").mkdir()
    rows = {}
    for k, r in tasks.items():
        info = compile_model(a, k)
        rows[k] = trial(a, k, r, info, "allow")
        require(rows[k] == trial(a, k, r, info, "deny"), "different snapshot")
        print(k, rows[k], flush=True)
    report = {
        "cases": len(rows),
        "allow_deny": len(rows),
        "adjacent": sum(r["adjacent"] for r in rows.values()),
        "prefix_lengths": sorted([r["executed_at"] for r in rows.values()]),
    }
    if not a.audit:
        write(a.dest / "records.json", rows)
        write(a.dest / "summary.json", report)
    require(
        read(a.dest / "records.json") == rows
        and read(a.dest / "summary.json") == report,
        "summary",
    )
    print(report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ["binary", "root", "prior", "dest"]:
        p.add_argument(name, type=Path)
    p.add_argument("--timeout", type=int, default=420)
    p.add_argument("--complete-prefix", action="store_true")
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
