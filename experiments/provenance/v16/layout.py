"""Sensitivity only. A literal is not necessarily a regular file."""

import argparse
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from checker16 import solve
from paired import get, index
from scan import FLAGS, digest, require, write


def bindings(m):
    candidates = {r["object"] for r in m.get("object_receipts", [])}
    types = {}
    for o in m["objects"]:
        path = o["path"]
        if o["cache"] or o.get("merge") or o["id"] not in candidates:
            continue
        if o["patterns"] != [path] or any(c in path for c in "?*["):
            continue
        if path in ("/workspace", "/runner-home", "/tmp", "/") or path.endswith("/"):
            continue
        job = o["job"]
        if any(
            k.startswith(f"file_j{job}_") and v["source"].startswith(path + "/")
            for k, v in m["variables"].items()
        ):
            continue
        types.setdefault((job, path), {"job": job, "step": o["step"], "path": path})
    return list(types.values())


def evaluate(args, item):
    key, roots, assumed = item
    source = args.bench / ("strict" if assumed else "watch") / key
    label = "both" if assumed else "layout"
    dest = args.output / label / key
    dest.mkdir()
    row = {"key": key, "mode": label, "declarations": len(roots)}
    shutil.copyfile(source / "input.yml", dest / "input.yml")
    flags = {
        "assume_upload_present": assumed,
        "trace_upload_presence": True,
        "upload_file_roots": roots,
    }
    write(dest / "types.json", flags)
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
    with (dest / "compile.log").open("xb") as f:
        p = subprocess.run(
            cmd, cwd=dest, check=False, stdout=f, stderr=subprocess.STDOUT
        )
    if p.returncode:
        require(
            p.returncode == 1
            and "upload_file_roots" in (dest / "compile.log").read_text(),
            key,
        )
        return dict(row, verdict="rejected")
    m = get(dest / "model.smv.map.json")
    require(m["upload_file_roots"] == roots, "scenario " + key)
    typed = {(r["job"], r["path"]) for r in roots}
    obj = {
        o["id"]: Path(o["path"]).name
        for o in m["objects"]
        if not o["cache"] and (o["job"], o["path"]) in typed
    }
    receipts = [
        r["received"]
        for r in m.get("member_receipts", [])
        if r["object"] in obj and r["relative_path"] == obj[r["object"]]
    ]
    row.update(named=len(receipts), model=digest(dest / "model.smv"))
    if not receipts:
        return dict(row, verdict="unexpressed")
    terms = {"initial": "TRUE", "member": "(" + " | ".join(sorted(receipts)) + ")"}
    result = solve(args, key, dest, dest, terms)
    return dict(row, verdict=result["answers"]["member"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("bench", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--timeout", type=int, default=60)
    p.add_argument("--bound", type=int, default=48)
    p.add_argument("--method", choices=["sat", "bdd"], default="sat")
    args = p.parse_args()
    args.output.mkdir()
    for label in ["layout", "both"]:
        (args.output / label).mkdir()
    cases = []
    items = index(args.bench / "orig")
    for key, row in items.items():
        if row.get("media") and not row["named"]:
            roots = bindings(get(args.bench / "orig" / key / "model.smv.map.json"))
            if roots:
                cases.extend([(key, roots, False), (key, roots, True)])
    require(len(cases) == 60, "cohort changed")
    write(
        args.output / "design.json",
        {
            "cases": cases,
            "binary": digest(args.binary),
            "solver": digest(Path(shutil.which("NuSMV"))),
            "timeout": args.timeout,
            "method": args.method,
            "bound": args.bound,
        },
    )
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda item: evaluate(args, item), cases))
    write(args.output / "all.json", rows)
    print(Counter((r["mode"], r["verdict"]) for r in rows))


if __name__ == "__main__":
    main()
