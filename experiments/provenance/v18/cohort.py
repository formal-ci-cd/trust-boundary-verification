"""Offline input coverage only. Do not query privileges, trust or actual repositories."""

import argparse
import json
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v16"))
from scan import FLAGS, classify, digest, inputs, require, write


def read(p):
    return json.loads(p.read_bytes())


def compile_one(binary, root, path, key, option, flatten=True):
    dest = root / key
    dest.mkdir()
    shutil.copyfile(path, dest / "input.yml")
    cmd = [
        binary,
        "compile",
        "./input.yml",
        *FLAGS,
        "--assume-upload-input",
        *option,
        "--output",
        "model.smv",
    ]
    with (dest / "compile.log").open("xb") as f:
        r = subprocess.run(
            cmd, cwd=dest, stdout=f, stderr=subprocess.STDOUT, check=False
        )
    row = {"key": key, "exit": r.returncode, "input": digest(path)}
    if r.returncode:
        require(r.returncode == 1, "abnormal exit " + key)
        return row
    p = dest / "model.smv"
    mapping = dest / "model.smv.map.json"
    m = read(mapping)
    st = m["received_reads"]
    row.update(
        model=digest(p),
        mapping=digest(mapping),
        bytes=p.stat().st_size,
        missing=len(st["missing"]),
        added=len(st["added"]),
        explicit=len(st["explicit"]),
        opaque=len(st["opaque"]),
        **classify(m),
    )
    if flatten:
        commands = b"read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho FINISHED\nquit\n"
        try:
            r = subprocess.run(
                ["NuSMV", "-int"],
                cwd=dest,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                input=commands,
                check=False,
                timeout=180,
            )
            (dest / "load.log").write_bytes(r.stdout)
            row["flat"] = (
                r.returncode == 0
                and b"NuSMV > FINISHED" in r.stdout
                and b"Number of bits:" in r.stdout
                and not any(
                    t in r.stdout.upper() for t in (b"ERROR", b"UNDEFINED", b"ABORTING")
                )
            )
        except subprocess.TimeoutExpired as error:
            (dest / "load.log").write_bytes(error.stdout or b"")
            row["flat"] = False
    return row


def pair(args, case):
    k, path = case
    base = args.before[k]
    require(digest(path) == base["source"], k)
    row = compile_one(
        args.binary, args.output / "free", path, k, ["--trace-received-reads"]
    )
    require(row["exit"] == base["exit"], "acceptance drift " + k)
    if row["exit"]:
        return row
    for f in ("media", "named", "objects", "material", "layouts"):
        require(row[f] == base[f], f + " changed " + k)
    if not row["media"]:
        return row
    off = compile_one(
        args.binary,
        args.output / "off",
        path,
        k,
        ["--trace-received-reads", "--no-opaque-reads"],
    )
    require(off["exit"] == 0 and row["input"] == off["input"], "off failed " + k)
    a = args.output / "free" / k
    b = args.output / "off" / k
    choices = {
        s["choice"] for s in read(a / "model.smv.map.json")["opaque_reads"]["sites"]
    }
    constraints = {"TRANS !" + c + "\n" for c in choices}
    old = (a / "model.smv").read_text()
    new = (b / "model.smv").read_text()
    if constraints:
        kept = []
        for line in new.splitlines(True):
            if line in constraints:
                constraints.remove(line)
            else:
                kept.append(line)
        new = "".join(kept)
    require(not constraints and old == new, "paired model drift " + k)
    row["off"] = off
    return row


def main(args):
    args.binary = args.binary.resolve()
    args.before = {r["key"]: r for r in read(args.base / "records.json")}
    cases = list(inputs(Path("outputs")))
    require(len(args.before) == len(cases) == 1000, "sample size")
    args.output.mkdir()
    for mode in ("free", "off"):
        (args.output / mode).mkdir()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda case: pair(args, case), cases))
    write(args.output / "records.json", rows)
    groups = {}
    for prefix in ("dev", "confirm", ""):
        cohort = [r for r in rows if r["key"].startswith(prefix)]
        ok = [r for r in cohort if not r["exit"]]
        cand = [r for r in ok if r["media"]]
        groups[prefix or "all"] = {
            "total": len(cohort),
            "compiled": len(ok),
            "flattened": sum(r["flat"] for r in ok),
            "receivers": len(cand),
            "both_flat": sum(r["flat"] and r["off"]["flat"] for r in cand),
            "named": sum(bool(r["named"]) for r in cand),
            "missing": sum(bool(r["missing"]) for r in cand),
            "sites": Counter(
                ("explicit" if r["explicit"] else "-")
                + ("opaque" if r["opaque"] else "-")
                for r in cand
            ),
        }
    print(groups)
    write(args.output / "summary.json", groups)
    require(
        groups["all"]["both_flat"] == groups["all"]["receivers"] == 92,
        "receiver population changed",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("base", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=4)
    main(p.parse_args())
