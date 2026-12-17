"""Conditional consistency of the literal-file layout. No execution existence inferred."""

import argparse
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from checker16 import solve
from layout_terms import questions
from paired import get
from scan import FLAGS, digest, require, write


def one(args, case):
    key, roots, strict = case
    label = "both" if strict else "layout"
    d = args.output / label / key
    d.mkdir()
    source = args.bench / "orig" / key / "input.yml"
    shutil.copyfile(source, d / "input.yml")
    write(
        d / "types.json",
        {
            "assume_upload_present": strict,
            "trace_upload_presence": True,
            "upload_file_roots": roots,
        },
    )
    cmd = [
        args.binary.resolve(),
        "compile",
        "./input.yml",
        *FLAGS,
        "--scenario",
        "types.json",
        "--output",
        "model.smv",
    ]
    with (d / "compile.log").open("xb") as log:
        p = subprocess.run(
            cmd, cwd=d, check=False, stdout=log, stderr=subprocess.STDOUT
        )
    if p.returncode:
        require(
            p.returncode == 1
            and "upload_file_roots" in (d / "compile.log").read_text(),
            key,
        )
        return {"key": key, "mode": label, "verdict": "rejected"}
    m = get(d / "model.smv.map.json")
    invariant, flags = questions(m)
    if not flags:
        return {
            "key": key,
            "mode": label,
            "verdict": "unexpressed",
            "model": digest(d / "model.smv"),
            "diagnostics": sorted({r["code"] for r in m["ir"]["diagnostics"]}),
        }
    condition = {"initial": "TRUE", "inconsistent": invariant}
    if args.mutate:
        # Broken monitor must be recognised on small controls.
        condition["inconsistent"] = "!" + flags[0]
    answer = solve(args, key, d, d, condition)["answers"]["inconsistent"]
    return {
        "key": key,
        "mode": label,
        "verdict": answer,
        "named": len(flags),
        "model": digest(d / "model.smv"),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("bench", type=Path)
    p.add_argument("design", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--timeout", type=int, default=40)
    p.add_argument("--bound", type=int, default=4)
    p.add_argument("--mutate", action="store_true")
    args = p.parse_args()
    args.method = "sat"
    cases = get(args.design)["cases"]
    if args.mutate:
        cases = cases[:2]
    args.output.mkdir()
    for label in ["layout", "both"]:
        (args.output / label).mkdir()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda case: one(args, case), cases))
    write(args.output / "all.json", rows)
    print(Counter((r["mode"], r["verdict"]) for r in rows))


if __name__ == "__main__":
    main()
