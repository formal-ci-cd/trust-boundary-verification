"""Exact joint output signatures on a closed two-input finite alphabet."""

import argparse
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

for v in ("v19", "v18"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / v))
import assess
import named
import recipes
import source
from cohort import digest, read, require, write

PIN = "18f6296d17aa56a194d17009a132350feea92a0a20ce57561594ed222dfeeae7"
RULES = ["all", "per-output", "per-edge"]
SETS = ["", "a", "b", "ab"]


def oracle(rule, mask):
    def allowed(subset):
        if rule == "all":
            return subset == mask
        if rule == "per-output":
            return subset in ("", mask)
        return set(subset) <= set(mask)

    return {
        "initial": "reach",
        "complete": "reach",
        "disagree": "unreachable",
        **{
            f"pair_{x or 'z'}_{y or 'z'}": "reach"
            if allowed(x) and allowed(y)
            else "unreachable"
            for x, y in product(SETS, repeat=2)
        },
    }


def design(root):
    root.mkdir()
    source.design(root / "seed")
    case = read(root / "seed/a0.json")
    require(not case.get("lineage_require_untrusted"), "need plain tracking")
    tasks = {}
    for trusted, rule in product("ab", RULES):
        key = trusted + "-" + rule
        d = root / key
        d.mkdir()
        (d / "input.yml").write_text(source.YAML)
        case["trace_lineage"] = "object_" + str("ab".index(trusted)) + ":f"
        case["opaque_flow"] = rule
        for obj in case["cache_inventory"]:
            obj["untrusted"] = obj["id"] != trusted
        write(d / "scenario.json", case)
        tasks[key] = {
            "trusted": trusted,
            "rule": rule,
            "inputs": {f.name: digest(f) for f in d.iterdir()},
            "masks": {m or "z": oracle(rule, m) for m in SETS},
        }
    write(root / "expected.json", tasks)
    print(digest(root / "expected.json"))


def premise(m, c, r):
    fields = m["opaque_reads"]["path_choices"]
    require(
        len(fields) == 6
        and len(m["member_receipts"]) == 2
        and len(m["received_reads"]["explicit"]) == 2,
        "domains",
    )
    require(
        m["opaque_reads"]["flow"] == c["rule"] and not m["received_reads"]["missing"],
        "mode",
    )
    order = ["TRANS may_read_j0"]
    for k, mask in fields.items():
        path = m["variables"][k]["source"]
        take = path in ["/workspace/" + x + "/f" for x in r if x in "ab"]
        order.append("TRANS " + ("" if take else "!") + mask)
        write_file = (
            "create_file"
            if path in ["/workspace/x.txt", "/workspace/y.txt"]
            else "keep_file"
        )
        order.append("TRANS write_" + k + " = " + write_file)
    names = {v["symbol"]: v for v in m["use_sites"]}
    common = (
        "(pc_j0 = done & "
        + " & ".join(o["received"] for o in m["member_receipts"])
        + ")"
    )
    bits = {}
    inconsistencies = []
    for site in m["received_reads"]["explicit"]:
        op = names[site["site"]]
        dest = Path(op["file"]).stem
        tracked = site["member_read"]
        alternate = op["privileged_symbol"]
        bits[dest] = {
            c["trusted"]: tracked,
            ("a" if c["trusted"] == "b" else "b"): alternate,
        }
        inconsistencies.append(f"({site['shared_read']} xor ({tracked} | {alternate}))")
    probes = {
        "initial": "TRUE",
        "complete": common,
        "disagree": f"({common} & ({' | '.join(inconsistencies)}))",
    }
    for x, y in product(SETS, repeat=2):
        terms = [common]
        for dest, want in [("x", x), ("y", y)]:
            for atom in "ab":
                terms.append(("" if atom in want else "!") + bits[dest][atom])
        probes[f"pair_{x or 'z'}_{y or 'z'}"] = "(" + " & ".join(terms) + ")"
    return "\n".join(order), probes


def trial(a, k, c):
    src = a.root / k
    d = a.dest / k
    require(c["inputs"] == {p.name: digest(p) for p in src.iterdir()}, "input")
    if not a.audit:
        d.mkdir()
        subprocess.run(
            [
                a.binary.resolve(),
                "compile",
                "input.yml",
                "--scenario",
                "scenario.json",
                "--output",
                (d / "base.smv").resolve(),
            ],
            cwd=src,
            check=True,
            capture_output=True,
        )
    m = read(d / "base.smv.map.json")
    base = (d / "base.smv").read_text().split("\nCTLSPEC ")[0]
    result = {}
    for mask, expected in c["masks"].items():
        out = d / mask
        model = out / "model.smv"
        trans, q = premise(m, c, mask)
        code = base + "\n" + trans + "\n"
        if not a.audit:
            out.mkdir()
            model.write_text(code)
        require(model.read_text() == code and q.keys() == expected.keys(), "properties")
        row = {}
        for method in ["sat", "backward"]:
            p = out / method
            if not a.audit:
                p.mkdir()
                write(p / "row.json", named.check(p, model, q, method, 24, 240, True))
            recipes.parse(
                (p / "commands").read_text(),
                q.keys(),
                24 if method == "sat" else 0,
                True,
            )
            row[method] = assess.verify_direct(p, model, q, True)
        result[mask] = row
        print(k, mask, flush=True)
    return result


def main(a):
    if not a.binary:
        return design(a.root)
    require(digest(a.root / "expected.json") == PIN, "pin")
    tasks = read(a.root / "expected.json")
    if not a.audit:
        a.dest.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        data = dict(
            zip(tasks, pool.map(lambda k: trial(a, k, tasks[k]), tasks), strict=True)
        )
    tally = []
    for k, c in tasks.items():
        for m, exp in c["masks"].items():
            for method, r in data[k][m].items():
                for prop, expect in exp.items():
                    if r[prop] != expect:
                        tally.append([k, m, method, prop, expect, r[prop]])
    proof = {
        "pin": PIN,
        "conditions": sum(map(len, data.values())),
        "comparisons_per_solver": sum(
            len(x["sat"]) for v in data.values() for x in v.values()
        ),
        "mismatch": tally,
    }
    shapes = {}
    for k, x in data.items():
        shapes[k] = sorted(
            m + ":" + name[5:]
            for m, row in x.items()
            for name, ans in row["sat"].items()
            if name.startswith("pair_") and ans == "reach"
        )
    proof["sat_sets"] = shapes
    if not a.audit:
        write(a.dest / "answers.json", data)
        write(a.dest / "summary.json", proof)
    require(
        data == read(a.dest / "answers.json")
        and proof == read(a.dest / "summary.json"),
        "drift",
    )
    print(len(tally), {k: len(v) for k, v in shapes.items()})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--binary", type=Path)
    p.add_argument("--dest", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
