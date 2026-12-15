"""Prove a stronger predicate. No assumptions, initial states or TRANS are added."""

import re
import subprocess
import sys
import tarfile
from pathlib import Path

from cohort_v3 import digest, load

COMMAND = b"""read_model -i model.smv
go_bmc
echo INITCHECK
check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"
echo SAVECHECK
check_invar_bmc_inc -a zigzag -k 2 -p "!v3_not_inductive"
echo COMPLETE
quit
"""


def augment(text):
    (manifest,) = re.findall("^  v3_inconsistent := (.+);$", text, re.M)
    terms = re.findall(
        r"\((object_\d+) & !\((outcome_j(\d+)_s(\d+)) = (v73756363657373)\)\)", manifest
    )
    if not terms or len(terms) != manifest.count("object_") or "v3_not_inductive" in text:
        raise ValueError("different property")
    bad = ["v3_inconsistent"]
    for obj, symbol, job, step, success in terms:
        # Post registration and object presence both require an already executed step.
        position = "pc_j" + job
        not_yet = " | ".join(
            f"{position} = {s}" for s in ["waiting", *(f"s{x}" for x in range(int(step) + 1))]
        )
        condition = obj
        if f"  {obj}_armed : boolean;" in text:
            condition = f"({obj} | {obj}_armed)"
        bad.append(f"({condition} & (!({symbol} = {success}) | ({not_yet})))")
    return text + "\nDEFINE\n  v3_not_inductive := (" + " | ".join(bad) + ");\n"


def parse(log, rc):
    text = log.decode(errors="replace").replace("NuSMV > ", "")
    if rc != 0 or re.search(
        r"error|\bundefined\b|aborting|not well typed|cannot assign|unknown command", text, re.I
    ):
        return "unknown"
    if re.findall(r"^(INITCHECK|SAVECHECK|COMPLETE) *$", text, re.M) != [
        "INITCHECK",
        "SAVECHECK",
        "COMPLETE",
    ]:
        return "unknown"
    first, second = text.split("SAVECHECK", 1)
    if (
        re.findall(r"^-- invariant (.*?) +is (true|false) *$", first, re.M) != [("FALSE", "false")]
        or "-> State:" not in first
    ):
        return "unknown"
    found = re.findall(r"^-- invariant (.*?) +is (true|false) *$", second, re.M)
    if found == [("!v3_not_inductive", "true")]:
        return "proved"
    if (
        found == [("!v3_not_inductive", "false")]
        and "-> State:" in second
        and re.search(r"^\s*v3_not_inductive = TRUE\s*$", second, re.M)
    ):
        return "counterexample"
    return "unknown"


def prepare(src, dest):
    dest.mkdir()
    for kind, expected in [("normal", "proved"), ("skip", "proved"), ("fault", "counterexample")]:
        d = dest / kind
        d.mkdir()
        (d / "model.smv").write_text(augment((src / kind / "model.smv").read_text()))
        p = subprocess.run(
            ["NuSMV", "-int"],
            input=COMMAND,
            cwd=d,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=90,
        )
        (d / "solver.log").write_bytes(p.stdout)
        actual = parse(p.stdout, p.returncode)
        if expected != actual:
            raise ValueError((kind, actual))
    records = load(src / "records.json")
    if len(records) != 107:
        raise ValueError("missing model")
    for r in records:
        name = f"{r['id']}.smv"
        if digest(src / name) != r["model"]:
            raise ValueError("changed source")
        (dest / name).write_text(augment((src / name).read_text()))
    (dest / "commands").write_bytes(COMMAND)
    (dest / "order").write_bytes((src / "order").read_bytes())
    with (dest / "SHA256SUMS").open("x") as f:
        for p in [dest / "commands", dest / "order", *sorted(dest.glob("*.smv"))]:
            print(digest(p), "", p.name, file=f)
    with tarfile.open(dest / "input.tar.gz", "x:gz") as t:
        for p in [
            dest / "commands",
            dest / "order",
            dest / "SHA256SUMS",
            *sorted(dest.glob("*.smv")),
        ]:
            t.add(p, arcname=p.name)
    print(digest(dest / "SHA256SUMS"))


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:]))
