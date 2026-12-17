"""Check I between W and P on the very same file-type hypotheses."""

import argparse
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from input_projection import project
from paired import get
from scan import FLAGS, digest, require, write


def one(key, root, binary, d):
    d.mkdir()
    src = root / "equiv" / "both" / key
    reference = root / "equiv" / "layout" / key
    context = get(src / "types.json")
    require(context.pop("assume_upload_present"), key)
    context["assume_upload_input"] = True
    write(d / "types.json", context)
    shutil.copyfile(src / "input.yml", d / "input.yml")
    cmd = [
        binary,
        "compile",
        "./input.yml",
        *FLAGS,
        "--scenario",
        "types.json",
        "--output",
        "model.smv",
    ]
    with (d / "compile.log").open("xb") as log:
        rc = subprocess.run(
            cmd, cwd=d, stdout=log, stderr=subprocess.STDOUT, check=False
        ).returncode
    if rc:
        require(
            rc == 1
            and "upload_file_roots" in (d / "compile.log").read_text()
            and not (src / "model.smv").exists()
            and not (reference / "model.smv").exists(),
            key,
        )
        return "rejected"
    m = get(d / "model.smv.map.json")
    masks = m["upload_presence"]
    strong = get(src / "model.smv.map.json")
    require(
        [{k: v for k, v in r.items() if k != "input_empty"} for r in masks]
        == strong["upload_presence"],
        key,
    )
    require(m.get("member_receipts") == strong.get("member_receipts"), key)
    original = (reference / "model.smv").read_text().splitlines()
    core, _ = project((d / "model.smv").read_text(), masks)
    clauses = {
        f"TRANS actor = {r['job'] + 1} -> !{r['empty']}" for r in masks if r["assumed"]
    }
    post = (src / "model.smv").read_text().splitlines()
    require(
        len(post) == len(core) + len(clauses)
        and original == core == [s for s in post if s not in clauses],
        key,
    )
    write(
        d / "checked.json",
        {
            mode: digest(path / "model.smv")
            for mode, path in [("input", d), ("layout", reference), ("both", src)]
        },
    )
    return "projected" if m.get("member_receipts") else "unexpressed"


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    keys = sorted({r["key"] for r in get(args.root / "equiv/all.json")})
    require(len(keys) == 30, "typed cohort")
    args.output.mkdir()
    outcomes = {
        k: one(k, args.root, args.binary.resolve(), args.output / k) for k in keys
    }
    write(args.output / "verified.json", outcomes)
    print(Counter(outcomes.values()))
