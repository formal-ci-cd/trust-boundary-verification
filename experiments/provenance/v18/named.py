"""Neutral, member-specific availability. No workflow, external Action or shell execution."""

import argparse
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v16"))
from checker16 import decode
from cohort import FLAGS, digest, read, require, write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from study import run_process


def jobs(layout):
    plan = {}
    index = read(layout / "records.json")
    for name, row in sorted(index.items()):
        group, key = name.split("/")
        if not group.endswith("-expand"):
            continue
        d = layout / name
        require(digest(d / "model.smv.map.json") == row["mapping"], name)
        m = read(d / "model.smv.map.json")
        require(not m["received_reads"]["missing"], name)
        candidates = sorted(
            {(r["object"], r["relative_path"]) for r in m["member_receipts"]}
        )
        for i, (obj, member) in enumerate(candidates):
            ident = key + "-" + str(i).zfill(3)
            require(ident not in plan and member != ".", ident)
            plan[ident] = {
                "folder": name,
                "source": row["source"],
                "types": row["types"],
                "obj": obj,
                "member": member,
            }
    require(len(plan) == 177, "cohort")
    return plan


def translate(a, row, d):
    folder = row["folder"]
    src = a.layout / folder
    infile = src / "input.yml"
    require(digest(infile) == row["source"], "input")
    shutil.copyfile(infile, d / "input.yml")
    symbol = row["obj"] + ":" + (row["member"] or ".")
    cmd = [
        a.binary.resolve(),
        "compile",
        "./input.yml",
        *FLAGS,
        "--assume-upload-input",
        "--track-received-paths",
        "--trace-lineage",
        symbol,
        "--output",
        "model.smv",
    ]
    if row["types"]:
        p = a.types / src.name / "types.json"
        require(digest(p) == row["types"], "type assumption")
        shutil.copyfile(p, d / "types.json")
        cmd += ["--scenario", "types.json"]
    with (d / "compile.log").open("xb") as f:
        r = subprocess.run(cmd, cwd=d, stdout=f, stderr=subprocess.STDOUT, check=False)
    if r.returncode:
        require(r.returncode == 1, "abnormal exit")
        return None
    m = read(d / "model.smv.map.json")
    require(
        m["lineage"]["source"] == symbol and not m["received_reads"]["missing"], symbol
    )
    return m


def questions(row, m):
    receipt = [
        r
        for r in m["member_receipts"]
        if (r["object"], r["relative_path"]) == (row["obj"], row["member"])
    ]
    require(receipt, "source")
    sites = {s["symbol"]: s for s in m["use_sites"]}

    def either(items):
        return "(" + " | ".join(sorted(set(items))) + ")"

    queries = {"initial": "TRUE"}
    for name, field in (("choice", "member_read"), ("decline", "member_not_read")):
        items = []
        for s in m["received_reads"]["opaque"]:
            step = sites[s["site"]]
            eligible = [
                r["received"]
                for r in receipt
                if r["job"] == step["job"] and r["step"] < step["step"]
            ]
            if eligible:
                items.append("(" + either(eligible) + " & " + s[field] + ")")
        if items:
            queries[name] = either(items)
    queries["receipt"] = either([r["received"] for r in receipt])
    return queries


def check(out, model, terms, method, bound, timeout, fast_exit=False):
    code = model.read_text().split("\nCTLSPEC ")[0]
    p = out / "q.smv"
    p.write_text(
        code
        + "\nDEFINE\n"
        + "".join(f"  v16_{k} := {expr};\n" for k, expr in terms.items())
    )
    commands = ["read_model -i q.smv"]
    if method == "backward":
        commands = [
            "set cone_of_influence",
            *commands,
            "go",
            "dynamic_var_ordering -e sift",
        ]
        op = "check_invar -s backward"
    else:
        commands += ["go_bmc"]
        op = f"check_invar_bmc_inc -a zigzag -k {bound}"
    for name in terms:
        commands += [
            f"echo BEGIN_{name}_V16",
            f'{op} -p "!v16_{name}"',
            f"echo END_{name}_V16",
        ]
    cmd = out / "commands"
    cmd.write_text("\n".join(commands + ["quit -x" if fast_exit else "quit", ""]))
    log = out / "result.log"
    row = run_process(["NuSMV", "-int"], out, log, cmd, timeout)
    ans = decode(
        log.read_text(errors="replace"), list(terms), row["exit"] or row["timeout"]
    )
    row.update(
        answers=ans,
        model=digest(p),
        commands=digest(cmd),
        base=digest(model),
        terms=terms,
    )
    return row


def trial(a, key, case):
    d = a.output / key
    d.mkdir()
    if a.prior:
        src = a.prior / key
        prev = read(src / "row.json")
        require(prev["case"] == case, key)
        require(
            digest(src / "model.smv") == prev["base"]
            and digest(src / "model.smv.map.json") == prev["mapping"],
            key,
        )
        m = read(src / "model.smv.map.json")
    else:
        src = d
        m = translate(a, case, d)
    if m is None:
        row = {"case": case, "status": "rejected", "key": key}
    else:
        terms = questions(case, m)
        if a.prior:
            require(prev["terms"] == terms, key)
            terms = {
                k: v
                for k, v in terms.items()
                if k == "initial" or prev["answers"][k] == "unknown"
            }
        row = check(d, src / "model.smv", terms, a.method, a.bound, a.timeout)
        row.update(
            case=case, key=key, status="run", mapping=digest(src / "model.smv.map.json")
        )
    write(d / "row.json", row)
    print(key, row["status"], row.get("elapsed_ms"), row.get("answers"), flush=True)
    return row


def main(a):
    plan = jobs(a.layout)
    if a.only:
        plan = {k: plan[k] for k in a.only}
    if a.prior:

        def pending(key):
            r = read(a.prior / key / "row.json")
            return r["status"] == "run" and "unknown" in r["answers"].values()

        plan = {k: v for k, v in plan.items() if pending(k)}
    a.output.mkdir()
    write(a.output / "plan.json", plan)
    write(
        a.output / "settings.json",
        {
            "binary": digest(a.binary),
            "solver": digest(Path(shutil.which("NuSMV"))),
            "method": a.method,
            "timeout": a.timeout,
            "bound": a.bound,
            "workers": a.workers,
        },
    )
    keys = sorted(plan, key=lambda k: (int(k.split("-")[-1]), k))
    with ThreadPoolExecutor(a.workers) as pool:
        rows = list(pool.map(lambda k: trial(a, k, plan[k]), keys))
    write(a.output / "records.json", rows)
    print(Counter(r["status"] for r in rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for f in ("binary", "layout", "types", "output"):
        p.add_argument(f, type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--bound", type=int, default=48)
    p.add_argument("--method", choices=["sat", "backward"], default="sat")
    p.add_argument("--prior", type=Path)
    p.add_argument("--only", nargs="+")
    main(p.parse_args())
