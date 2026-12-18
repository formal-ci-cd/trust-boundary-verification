"""Read the actual L2 counterexamples and partition the same queries by rights."""

import argparse
import re
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from order import PIN, assess, digest, named, read, recipes, require, write

QUESTIONS = ["initial", "live", "origin", "l2"]
METHODS = ["sat", "backward"]
PARTS = list(product((0, 1), repeat=2))


def witness(d, m, route, last):
    log = (d / "result.log").read_text()
    body = log.split("BEGIN_l2_V16")[1].split("END_l2_V16")[0]
    states = []
    values = {}
    for line in body.splitlines():
        if re.fullmatch(r"  -> State: \d+\.\d+ <-", line):
            values = values.copy()
            states.append(values)
        else:
            part = re.fullmatch(r"    (\w+) = (\w+)", line)
            if part and states:
                values[part[1]] = part[2]
    require(len(states) > 1, "states")

    def rise(name):
        bits = [s[name] for s in states]
        require(
            bits[0] == "FALSE" and bits[-1] == "TRUE" and bits == sorted(bits),
            "not a rising flag: " + name,
        )
        return bits.index("TRUE")

    save = rise("object_0")
    [reader] = m["received_reads"]["explicit"]
    [site] = [s for s in m["use_sites"] if s["symbol"] == reader["site"]]
    take = rise(reader["member_privileged_untrusted_read"])
    require(
        states[take - 1]["pc_j1"] == "s" + str(site["step"])
        and rise(site["scoped_write"]["contents"]) == take,
        "read point",
    )
    origins = []
    for r in m["member_receipts"]:
        i = rise(r["received"])
        require(
            save < i and states[i - 1]["pc_j1"] == "s" + str(r["step"]), "restore point"
        )
        if i < take and r["destination"] == site["file"]:
            origins.append((i, r["step"]))
    require(origins, "no preceding delivery")
    delivered, chosen = max(origins)
    require(chosen == last and route in ("any", str(chosen)), "route")
    var = "lineage_file_j1_v" + site["file"].encode().hex() + "_shared"
    require(all(s[var] == "TRUE" for s in states[delivered:take]), "lost tag")

    def config(x):
        values = {s[x] for s in states}
        require(len(values) == 1 and values <= {"TRUE", "FALSE"}, "configuration")
        return int("TRUE" in values)

    flags = f"{config('fork_r0')}{config('send_write_tokens')}"
    require(flags != "10", "wrong permission")
    return flags


def run(a, key, row, c):
    source = a.root / "current" / key
    base = source / "model.smv"
    manifest = source / "model.smv.map.json"
    require(row["model"] == digest(base) and row["map"] == digest(manifest), "source")
    m = read(manifest)
    terms = read(source / "sat/row.json")["terms"]
    q = {"initial": "TRUE"}
    for fork, sent in PARTS:
        cls = (
            ("" if fork else "!")
            + "fork_r0 & "
            + ("" if sent else "!")
            + "send_write_tokens"
        )
        for name in QUESTIONS:
            q[f"{name}_{fork}{sent}"] = f"({cls} & {terms[name]})"
    found = {}
    answer = {}
    for meth in METHODS:
        old = source / meth
        require(assess.verify_direct(old, base, terms, True) == row[meth], "original")
        if row[meth]["l2"] == "reach":
            found[meth] = witness(old, m, key.split("/")[1], c["last"])
        d = a.out / key / meth
        if not a.audit:
            d.mkdir(parents=True)
            write(d / "row.json", named.check(d, base, q, meth, 24, 120, True))
        recipes.parse(
            (d / "commands").read_text(), q.keys(), 24 if meth == "sat" else 0, True
        )
        answer[meth] = assess.verify_direct(d, base, q, True)
    return {"original": found, "derived": answer}


def main(a):
    plan = a.root / "plan/plan.json"
    require(digest(plan) == PIN, "plan")
    entries = read(plan)
    records = read(a.root / "current/rows.json")
    require(len(records) == 96, "rows")
    if not a.audit:
        a.out.mkdir()
    rows = {}
    counts = defaultdict(Counter)
    flags = defaultdict(Counter)
    diffs = []
    for k, c in entries.items():
        if "-pull_request-" not in k:
            continue
        for i, route in enumerate(["any", *sorted(set(c["expected"]) - {"any"})]):
            key = k + "/" + route
            row = run(a, key, records[key], c)
            rows[key] = row
            for meth, f in row["original"].items():
                flags[meth][f] += 1
            for x, y in PARTS:
                for name in QUESTIONS:
                    want = c["expected"][route][name] and not (
                        name == "l2" and (x, y) == (1, 0)
                    )
                    prop = f"{name}_{x}{y}"
                    for meth in METHODS:
                        val = row["derived"][meth][prop]
                        if val != ("reach" if want else "unreachable"):
                            diffs.append([key, meth, prop, want, val])
                    counts[str(i)][prop] += int(
                        all(row["derived"][meth][prop] == "reach" for meth in METHODS)
                    )
        print(k, flush=True)
    require(len(rows) == 48, "original models")
    summary = {
        "models": len(rows),
        "per_solver": len(rows) * 17,
        "original_witness_settings": flags,
        "reached": counts,
        "differences": diffs,
    }
    for name, data in [("rows", rows), ("summary", summary)]:
        file = a.out / (name + ".json")
        if not a.audit:
            write(file, data)
        require(data == read(file), "audit")
    # The solver can choose any witness. Compare the truth table independently.
    saved = read(Path(__file__).with_name("rights.json"))
    for field in ["models", "per_solver", "reached", "differences"]:
        require(saved[field] == summary[field], "changed partition " + field)
    print(flags, len(diffs))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
