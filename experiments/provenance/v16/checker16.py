"""Non-vacuity probes for upload only. Do not execute any workflow or classify security."""

import argparse
import json
import re
import shutil
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scan import digest, require, write


def terms(rows):
    def any_of(parts):
        return "(" + " | ".join(sorted(set(parts))) + ")"

    objects = [o for row in rows for o in row["objects"]]
    return {
        "initial": "TRUE",
        "resolved_attempt": any_of(
            f"({r['attempted']} & upload_j{r['job']}_s{r['step']}_resolved)"
            for r in rows
        ),
        "saved": any_of(objects) if objects else "FALSE",
        "empty_before": any_of(r["empty"] for r in rows),
        "unresolved_before": any_of(r["unresolved"] for r in rows),
    }


def decode(log, keys, status):
    unknown = dict.fromkeys(keys, "unknown")
    if status or re.search(r"(?im)\b(?:error|aborting|undefined|syntax error)\b", log):
        return unknown
    if not keys or len(set(keys)) != len(keys) or "initial" not in keys:
        raise ValueError("Missing or repeated query")
    windows = re.findall(r"(BEGIN|END)_(\w+?)_V16\b", log)
    if (
        len(windows) != len(keys) * 2
        or windows[0] != ("BEGIN", "initial")
        or any(
            windows[i] != ("BEGIN", windows[i + 1][1]) or windows[i + 1][0] != "END"
            for i in range(0, len(windows), 2)
        )
    ):
        return unknown
    out = {}
    for k in keys:
        start = f"BEGIN_{k}_V16"
        end = f"END_{k}_V16"
        if log.count(start) != 1 or log.count(end) != 1:
            return unknown
        section = log.split(start)[1].split(end)[0]
        ans = re.findall(r"-- invariant\s+!v16_" + k + r"\s+is (true|false)\b", section)
        if len(ans) != 1 or section.count("-- invariant ") != 1:
            out[k] = "unknown"
        else:
            out[k] = "reach" if ans == ["false"] else "unreachable"
    return out if out["initial"] == "reach" else unknown


def one(args, key):
    source = args.input / key
    dest = args.output / key
    dest.mkdir()
    mapping = json.loads((source / "model.smv.map.json").read_bytes())
    conditions = terms(mapping["upload_presence"])
    return solve(args, key, source, dest, conditions)


def solve(args, key, source, dest, conditions, observer=""):
    code = (source / "model.smv").read_text().split("\nCTLSPEC ")[0]
    model = dest / "q.smv"
    model.write_text(
        code
        + "\n"
        + observer
        + "\nDEFINE\n"
        + "".join(f"  v16_{k} := {v};\n" for k, v in conditions.items())
    )
    sat = args.method == "sat"
    check = f"check_invar_bmc_inc -a zigzag -k {args.bound}" if sat else "check_invar"
    commands = ["read_model -i q.smv", "go_bmc" if sat else "go"]
    if args.method == "backward":
        commands.insert(0, "set cone_of_influence")
        commands.append("dynamic_var_ordering -e sift")
        check += " -s backward"
    for k in conditions:
        commands += [
            f"echo BEGIN_{k}_V16",
            f'{check} -p "!v16_{k}"',
            f"echo END_{k}_V16",
        ]
    cmd = dest / "commands"
    cmd.write_text("\n".join(commands + ["quit", ""]))
    log = dest / "result.log"
    start = time.monotonic()
    with log.open("xb") as f:
        try:
            status = subprocess.run(
                ["NuSMV", "-int"],
                check=False,
                cwd=dest,
                input=cmd.read_bytes(),
                stdout=f,
                stderr=subprocess.STDOUT,
                timeout=args.timeout,
            ).returncode
        except subprocess.TimeoutExpired:
            status = "timeout"
    ms = round((time.monotonic() - start) * 1000)
    result = {
        "key": key,
        "model": digest(model),
        "log": digest(log),
        "status": status,
        "ms": ms,
        "answers": decode(log.read_text(errors="replace"), list(conditions), status),
    }
    write(dest / "row.json", result)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--timeout", type=int, default=15)
    p.add_argument("--bound", type=int, default=32)
    p.add_argument("--method", choices=["bdd", "sat", "backward"], default="sat")
    p.add_argument("--retry", type=Path)
    p.add_argument("--only", nargs="+")
    args = p.parse_args()
    rows = json.loads((args.input / "records.json").read_text())
    keys = [r["key"] for r in rows if r.get("upload_count")]
    if args.retry:
        old = json.loads((args.retry / "all.json").read_text())
        keys = [r["key"] for r in old if "unknown" in r["answers"].values()]
    if args.only:
        keys = [key for key in keys if key in args.only]
        require(set(keys) == set(args.only), "key outside cohort")
    require((keys or args.retry) and len(keys) == len(set(keys)), "empty or duplicate")
    args.output.mkdir()
    write(
        args.output / "parameters.json",
        {
            "solver": digest(Path(shutil.which("NuSMV"))),
            "bound": args.bound,
            "timeout": args.timeout,
            "method": args.method,
            "keys": keys,
        },
    )
    with ThreadPoolExecutor(args.workers) as pool:
        records = list(pool.map(lambda key: one(args, key), keys))
    write(args.output / "all.json", records)
    if not records:
        return
    print({k: Counter(r["answers"][k] for r in records) for k in records[0]["answers"]})


if __name__ == "__main__":
    main()
