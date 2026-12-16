"""Strengthen the goal; never restrict the transition relation."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from members import check, read, sha

COMMAND = b"""read_model -i model.smv
go_bmc
echo INITCHECK
check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"
echo GOAL
check_invar_bmc_inc -a zigzag -k 8 -p "!v11_bad"
echo COMPLETE
quit
"""


def decide(body, rc):
    s = body.decode(errors="replace").replace("NuSMV > ", "")
    if rc or re.search("error|undefined|aborting|unknown command|not well typed", s, re.IGNORECASE):
        return "unknown"
    if re.findall(r"^(INITCHECK|GOAL|COMPLETE) *$", s, re.MULTILINE) != [
        "INITCHECK",
        "GOAL",
        "COMPLETE",
    ]:
        return "unknown"
    a, b = s.split("GOAL")
    if (
        re.findall(r"^-- invariant (\S+) +is (true|false) *$", a, re.MULTILINE)
        != [("FALSE", "false")]
        or "-> State: 1.1 <-" not in a
    ):
        return "unknown"
    ans = re.findall(r"^-- invariant (\S+) +is (true|false) *$", b, re.MULTILINE)
    if ans == [("!v11_bad", "true")]:
        return "proved"
    if ans == [("!v11_bad", "false")] and "-> State: 2.1 <-" in b:
        return "counterexample"
    return "unknown"


def main(root, out):
    out.mkdir()
    index = read(root / "main/index.json")
    extra = read(root / "extra.json")
    [case] = [k for k, v in extra.items() if v["status"] == "unconfirmed"]
    r = index[int(case)]
    for item in r["entries"].values():
        match = re.fullmatch(r"outcome_j(\d+)_s(\d+)", item["outcome"])
        check(
            match and int(match[1]) == item["job"] and int(match[2]) > item["step"],
            "not a reverse candidate",
        )
    src = root / "main" / (case + ".smv")
    check(sha(src) == r["model"], "model")
    results = {}
    for label, f in [
        ("normal", root / "clean/artifact-normal/model.smv"),
        ("skip", root / "clean/artifact-skip/model.smv"),
        ("reverse", src),
    ]:
        wd = out / label
        wd.mkdir()
        goal = wd / "model.smv"
        shutil.copyfile(f, goal)
        with goal.open("ab") as h:
            h.write(b"\nDEFINE\n  v11_bad := v3_received | v3_not_inductive;\n")
        (wd / "commands").write_bytes(COMMAND)
        p = subprocess.run(
            ["NuSMV", "-int"],
            input=COMMAND,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=wd,
            timeout=180,
            check=False,
        )
        log = wd / "log"
        log.write_bytes(p.stdout)
        status = decide(p.stdout, p.returncode)
        if label == "normal":
            check(
                status == "counterexample"
                and "v3_received = TRUE" in p.stdout.decode().split("GOAL")[1],
                "positive",
            )
        if label == "skip":
            check(status == "proved", "skip")
        results[label] = {"status": status, "base": sha(f), "augmented": sha(goal), "log": sha(log)}
        print(label, status, flush=True)
    (out / "report.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
