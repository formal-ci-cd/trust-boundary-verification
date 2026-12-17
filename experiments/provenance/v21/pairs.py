"""One shared environment, except for the reader's single Boolean decision."""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
import mini
from checker16 import decode
from scan import digest, require, write

VARIANTS = (
    "opaque",
    "direct",
    "replace",
    "skip",
    "absent",
    "forward",
    "constant",
    "free",
)


def predict(variant, untrusted, rights):
    has = variant != "absent"
    opportunity = variant not in ("absent", "replace", "skip")
    source = opportunity and untrusted
    direct = variant in ("direct", "skip")
    authorized = untrusted and rights
    depends = variant in ("forward", "free")
    result = {
        "initial": True,
        "finished": True,
        "ready": True,
        "received": has,
        "prior_difference": False,
        "one_sided_done": False,
        "paired_choice": opportunity,
        "paired_origin": source,
        "paired_authorized": source and rights,
        "wrong_direction": False,
        "direct_both": direct and authorized,
        "left_only": depends and authorized,
        "right_only": False,
        "direct_equal": not (variant == "forward" and authorized),
        "direct_neither": not (authorized and (variant == "forward" or direct)),
        "input_before": has and variant != "replace" and untrusted,
        "outcome_mismatch": False,
    }
    return {k: "reach" if x else "unreachable" for k, x in result.items()}


def design(root):
    root.mkdir()
    plan = {}
    for tech, untrusted, rights, variant in product(
        ("artifact", "cache"), (False, True), (False, True), VARIANTS
    ):
        key = f"{tech}-{int(untrusted)}-{int(rights)}-{variant}"
        d = root / key
        mini.make(
            d,
            tech,
            untrusted,
            rights,
            variant == "absent",
            variant == "replace",
            "skip" if variant == "skip" else "make",
            False,
        )
        if variant not in ("opaque", "absent"):
            path = (
                "answer.txt"
                if variant in ("forward", "constant", "free")
                else "store/item.txt"
            )
            with (d / "consumer.yml").open("a") as f:
                f.write(f"      - run: cat {path}\n")
        plan[key] = {
            "files": {p.name: digest(p) for p in d.iterdir()},
            "expected": predict(variant, untrusted, rights),
        }
    write(root / "plan.json", plan)
    print(digest(root / "plan.json"))


def compose(code, m, variant, tie=False):
    [site] = m["opaque_reads"]["sites"]
    require(
        not m["received_reads"]["missing"] and len(m["member_receipts"]) == 1,
        "coverage",
    )
    require(m["lineage"]["require_untrusted"], "source")
    [receipt] = m["member_receipts"]
    j, s = site["job"], site["step"]
    require(receipt["job"] == j and receipt["step"] < s, "ordering")
    header, rest = code.split("\nFROZENVAR\n")
    shared, body = rest.split("\nVAR\n")
    main = header.splitlines()
    require(main[1] == "MODULE main" and main[2].startswith("CONSTANTS "), "model")
    args = re.findall(r"^  (\w+) : [^\n]+;$", shared, re.MULTILINE)
    require(
        len(set(args)) == len(args) == len(shared.splitlines()) - 1
        and shared.splitlines().count("IVAR") == 1,
        "parameters",
    )
    choice = site["choice"]
    require(
        choice in args and f"  {choice} : boolean;" in shared.split("IVAR\n")[1],
        "decision",
    )
    shared = shared.replace(f"  {choice} : boolean;\n", "")
    require(choice not in shared, "unexpected declaration")
    logic, props = body.split("\nCTLSPEC ", 1)
    require(
        all(x.startswith("CTLSPEC ") for x in ("CTLSPEC " + props).splitlines()), "spec"
    )
    raw, equations = logic.split("\nDEFINE\n", 1)
    states = re.findall(r"^  (\w+) : ", raw, re.MULTILINE)
    require(len(states) == len(set(states)) == len(raw.splitlines()), "vars")
    initial = re.findall(r"^  init\((\w+)\)", logic, re.MULTILINE)
    initial += re.findall(r"^INIT (\w+) in \{\w+\}$", logic, re.MULTILINE)
    nxt = re.findall(r"^  next\((\w+)\)", logic, re.MULTILINE)
    require(sorted(initial) == sorted(states) == sorted(nxt), "state definitions")
    require(
        "{" not in re.sub(r" in \{[\w, ]+\}", "", equations)
        and "union" not in equations,
        "implicit choices",
    )

    def instance(value):
        return ", ".join(value if x == choice else x for x in args)

    text = (
        header
        + "\nFROZENVAR\n"
        + shared
        + "\nVAR\n  a : sample("
        + instance("TRUE")
        + ");\n  b : sample("
        + instance("TRUE" if tie else "FALSE")
        + ");\n"
    )
    decisions = []
    for field, mask in m["opaque_reads"]["path_choices"].items():
        path = m["variables"][field]["source"]
        output = path == "/workspace/answer.txt"
        decisions.extend(
            [
                ("" if path == "/workspace/store/item.txt" else "!") + mask,
                "write_" + field + " = " + ("create_file" if output else "keep_file"),
            ]
        )
        if not output or variant != "free":
            decisions.append(
                ("" if output and variant == "forward" else "!") + "depends_" + field
            )
    require(
        all(f.split()[0].lstrip("!") in args for f in decisions), "undefined control"
    )
    text += "".join("TRANS " + x + "\n" for x in decisions + ["cancel_job = 0"])

    def both(atom):
        return f"(a.{atom} & b.{atom})"

    def equal(atom):
        return f"(a.{atom} = b.{atom})"

    same = "(" + " & ".join(equal(x) for x in states) + ")"
    pc = f"pc_j{j}"
    outcome = f"outcome_j{j}_s{s}"
    before = f"(a.{outcome} = v70656e64696e67 & b.{outcome} = v70656e64696e67)"
    ready = f"(a.{pc} = s{s} & b.{pc} = s{s})"
    terminal = f"(a.{pc} = done & b.{pc} = done)"
    selected = "received_opaque_member_read"
    declined = "received_opaque_member_not_read"
    explicit = "received_explicit_member_privileged_untrusted_read"
    seed = (
        "lineage_file_j"
        + str(j)
        + "_v"
        + b"/workspace/store/item.txt".hex()
        + "_shared"
    )
    require(seed in states, "missing current source")
    base = {
        "initial": "TRUE",
        "finished": terminal,
        "ready": ready,
        "prior_difference": f"({before} & !{same})",
        "one_sided_done": f"((a.{pc} = done) xor (b.{pc} = done))",
        "input_before": f"({ready} & {both(seed)})",
        "outcome_mismatch": f"!{equal(outcome)}",
    }
    probes = {
        "received": both(receipt["received"]),
        "paired_choice": f"a.{site['shared_read']} & b.{site['shared_not_read']}",
        "paired_origin": f"a.{selected} & b.{declined}",
        "paired_authorized": f"a.{site['privileged_untrusted_read']} & a.{selected} & b.{declined}",
        "wrong_direction": f"a.{declined} | b.{selected}",
        "direct_both": both(explicit),
        "left_only": f"a.{explicit} & !b.{explicit}",
        "right_only": f"!a.{explicit} & b.{explicit}",
        "direct_equal": equal(explicit),
        "direct_neither": f"!a.{explicit} & !b.{explicit}",
    }
    base.update({k: f"({terminal} & ({v}))" for k, v in probes.items()})
    text += "DEFINE\n" + "".join(f"  v16_{name} := {v};\n" for name, v in base.items())
    return text + "MODULE sample(" + ", ".join(args) + ")\nVAR\n" + logic + "\n", list(
        base
    )


def solve(d, method, keys):
    cmd = ["read_model -i pair.smv"]
    if method == "sat":
        cmd += ["go_bmc"]
        op = "check_invar_bmc_inc -a zigzag -k 24"
    else:
        cmd = ["set cone_of_influence", *cmd, "go", "dynamic_var_ordering -e sift"]
        op = "check_invar -s backward"
    for k in keys:
        cmd.extend([f"echo BEGIN_{k}_V16", f'{op} -p "!v16_{k}"', f"echo END_{k}_V16"])
    commands = d / (method + ".in")
    commands.write_text("\n".join(cmd + ["quit", ""]))
    log = d / (method + ".log")
    with log.open("xb") as f:
        try:
            rc = subprocess.run(
                ["NuSMV", "-int"],
                cwd=d,
                input=commands.read_bytes(),
                stdout=f,
                stderr=subprocess.STDOUT,
                timeout=100,
                check=False,
            ).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    return {
        "status": rc,
        "commands": digest(commands),
        "log": digest(log),
        "answers": decode(log.read_text(errors="replace"), keys, rc),
    }


def one(a, k, case):
    src = a.root / k
    d = a.out / k
    d.mkdir()
    require({p.name: digest(p) for p in src.iterdir()} == case["files"], "input")
    names = [p for p in ("source.yml", "consumer.yml") if p in case["files"]]
    cmd = [
        a.binary.resolve(),
        "compile",
        *names,
        "--scenario",
        "scenario.json",
        "--opaque-flow",
        "per-output",
        "--per-path-opaque-reads",
        "--lineage-require-untrusted",
        "--output",
        (d / "base.smv").resolve(),
    ]
    with (d / "build.log").open("xb") as f:
        subprocess.run(cmd, cwd=src, stdout=f, stderr=subprocess.STDOUT, check=True)
    m = json.loads((d / "base.smv.map.json").read_bytes())
    variant = k.split("-")[-1]
    text, keys = compose((d / "base.smv").read_text(), m, variant, a.tie)
    require(set(keys) == case["expected"].keys(), "expectations")
    (d / "pair.smv").write_text(text)
    row = {
        "key": k,
        "base": digest(d / "base.smv"),
        "mapping": digest(d / "base.smv.map.json"),
        "model": digest(d / "pair.smv"),
    }
    for method in ("sat", "backward"):
        row[method] = solve(d, method, keys)
    write(d / "result.json", row)
    print(k, row["sat"]["status"], row["backward"]["status"], flush=True)
    return row


def main(a):
    if not a.pin:
        return design(a.root)
    plan = a.root / "plan.json"
    require(digest(plan) == a.pin, "plan drift")
    cases = json.loads(plan.read_bytes())
    require(len(cases) == 64, "cohort")
    keys = ["artifact-1-1-free", "cache-1-1-forward"] if a.pilot else sorted(cases)
    a.out.mkdir()
    with ThreadPoolExecutor(a.workers) as pool:
        rows = list(pool.map(lambda k: one(a, k, cases[k]), keys))
    write(a.out / "records.json", rows)
    totals = {}
    mismatches = []
    for method in ("sat", "backward"):
        counts = Counter()
        for r in rows:
            expected = cases[r["key"]]["expected"].copy()
            if a.tie:
                both = (
                    expected["direct_both"] == "reach"
                    or expected["left_only"] == "reach"
                )
                wrong = expected["paired_origin"]
                for k in (
                    "left_only",
                    "paired_choice",
                    "paired_origin",
                    "paired_authorized",
                ):
                    expected[k] = "unreachable"
                expected.update(
                    direct_both="reach" if both else "unreachable",
                    direct_equal="reach",
                    wrong_direction=wrong,
                )
            for q, v in r[method]["answers"].items():
                if v != expected[q]:
                    mismatches.append([r["key"], q, method, expected[q], v])
                if v == "reach":
                    counts[q] += 1
        totals[method] = dict(counts)
    write(
        a.out / "summary.json",
        {
            "plan": a.pin,
            "tied": a.tie,
            "pairs": len(rows),
            "per_solver": sum(len(x["sat"]["answers"]) for x in rows),
            "reach": totals,
            "differences": mismatches,
        },
    )
    print(totals, len(mismatches), mismatches[:2])
    require(not mismatches, "differences")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--pin")
    p.add_argument("--binary", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--tie", action="store_true")
    main(p.parse_args())
