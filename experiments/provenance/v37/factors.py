"""Evaluate syntactic choices on a frozen set of synthetic SMV queries."""

import argparse
import re
import shutil
import sys
from collections import Counter
from itertools import product
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v34"))
import constant
from constant import assess, digest, named, read, recipes, require, write

MASKS = ["none", "read", "write", "both"]
ORDER = ["default", "sift"]
COMMAND = "dynamic_var_ordering -e sift\n"
TERMS = ["initial", "both", "single"]


def inputs():
    original = read(V / "v19/scale.json")
    cases = ["per-edge-4"] + [
        f"{r['mode']}-{r['inputs']}" for r in original if r["backward"]["timeout"]
    ]
    require(len(set(cases)) == len(cases) == 6, "target set")
    return cases


def specialize(code, n, option):
    full, _ = constant.reduced(code, n)
    fixed = constant.bindings(code, n)
    attrs = {"read": "select_read_", "write": "write_", "none": "unused_", "both": ""}
    selected = {k: v for k, v in fixed.items() if k.startswith(attrs[option])}
    result = []
    count = 0
    for before, after in zip(
        code.splitlines(keepends=True), full.splitlines(keepends=True), strict=True
    ):
        if before == after:
            result.append(before)
            continue
        pieces = re.split(r"(\w+)", before)
        count += sum(x in selected for x in pieces)
        line = "".join(selected.get(x, x) for x in pieces)
        require(
            "".join(fixed.get(x, x) for x in re.split(r"(\w+)", line)) == after,
            "not complementary",
        )
        result.append(line)
    output = "".join(result)
    require(constant.bindings(output, n) == fixed, "pins")
    require(
        (output == code) == (option == "none")
        and (output == full) == (option == "both"),
        "factor",
    )
    return output, count


def window(d):
    log = (d / "result.log").read_text(errors="replace")
    last = "startup"
    for name in TERMS:
        if f"BEGIN_{name}_V16" in log:
            last = name
        if f"END_{name}_V16" in log:
            last = "after_" + name
    return last


def trial(a, phase, key, mask, order, pins):
    base = a.source / key
    for name, h in pins.items():
        require(digest(base / name) == h, "base " + name)
    n = int(key.rsplit("-", 1)[1]) + 3
    text, replaced = specialize((base / "model.smv").read_text(), n, mask)
    d = a.dest / phase / key / (mask + "-" + order)
    model = d / "model.smv"
    commands = (base / "backward/commands").read_text()
    require(commands.count(COMMAND) == 1, "ordering")
    recipes.parse(commands, TERMS, 0, False)
    if order == "default":
        commands = commands.replace(COMMAND, "")
    terms = read(base / "sat/record.json")["terms"]
    q = (base / "sat/q.smv").read_text()
    orig = (base / "model.smv").read_text()
    require(
        q.startswith(orig)
        and q[len(orig) :]
        == "\nDEFINE\n" + "".join(f"  v16_{k} := {terms[k]};\n" for k in TERMS),
        "same queries",
    )
    qtext = text + q[len(orig) :]
    cmd = d / "commands"
    inp = d / "q.smv"
    log = d / "result.log"
    if not a.audit:
        d.mkdir(parents=True)
        model.write_text(text)
        cmd.write_text(commands)
        inp.write_text(qtext)
    require(
        model.read_text() == text
        and inp.read_text() == qtext
        and cmd.read_text() == commands,
        "procedure drift",
    )
    if not a.audit:
        info = named.run_process(["NuSMV", "-int"], d, log, cmd, 60)
        answers = named.decode(
            log.read_text(errors="replace"), TERMS, info["timeout"] or info["exit"]
        )
        info.update(
            answers=answers,
            terms=terms,
            model=digest(inp),
            commands=digest(cmd),
            base=digest(model),
        )
        write(d / "row.json", info)
    info = read(d / "row.json")
    require(info["terms"] == terms, "terms")
    ans = assess.verify_direct(d, model, terms, True)
    expect = {
        "initial": "reach",
        "both": "reach",
        "single": "unreachable" if key.startswith("legacy-") else "reach",
    }
    if info["timeout"]:
        require(
            info["elapsed_ms"] >= 59990 and set(ans.values()) == {"unknown"}, "timeout"
        )
    elif info["exit"] == 0:
        require(ans == expect, "answer")
    else:
        require(set(ans.values()) == {"unknown"}, "exit with answer")
    result = {
        f: info[f]
        for f in (
            "exit",
            "timeout",
            "elapsed_ms",
            "rss_bytes",
            "cpu_ms",
            "answers",
            "commands",
            "model",
            "log",
        )
    }
    result.update(replaced=replaced, stage=window(d))
    print(
        phase,
        key,
        mask,
        order,
        info["exit"],
        result["stage"],
        info["elapsed_ms"],
        flush=True,
    )
    return result


def main(a):
    pins = read(V / "v34/model-pins.json")
    cases = inputs()
    if not a.audit:
        a.dest.mkdir()
    records = {}
    steps = list(product(cases, MASKS, ORDER))
    for phase, rows in [("forward", steps), ("reverse", reversed(steps))]:
        for key, mask, order in rows:
            result = trial(a, phase, key, mask, order, pins[key])
            records[f"{phase}/{key}/{mask}-{order}"] = result
    counts = {}
    for mask, order in product(MASKS, ORDER):
        token = mask + "-" + order
        q = [r for k, r in records.items() if k.endswith("/" + token)]
        require(len(q) == 12, "sample")
        counts[token] = {
            "completed": sum(not r["timeout"] and not r["exit"] for r in q),
            "timeouts": Counter(r["stage"] for r in q if r["timeout"]),
            "error": sum(not r["timeout"] and bool(r["exit"]) for r in q),
            "median_budget_ms": median(r["elapsed_ms"] for r in q),
            "max_rss_bytes": max(r["rss_bytes"] for r in q),
        }
    result = {
        "solver": digest(Path(shutil.which("NuSMV"))),
        "counts": counts,
        "measurements": records,
    }
    if not a.audit:
        write(a.dest / "results.json", result)
    require(result == read(a.dest / "results.json"), "summary")
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
