"""Look only for an activation witness of the already specified translation invariant."""

import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from cohort_v3 import digest, load
from consistency_audit import validate


def request(k):
    return f"""read_model -i model.smv
go_bmc
echo LIVE
check_ltlspec_bmc_onepb -p "G !v3_created" -k {k} -l X
echo COMPLETE
quit
""".encode()


def activation(data, code, k):
    text = data.decode(errors="replace").replace("NuSMV > ", "")
    if code or re.search(
        r"error|\bundefined\b|aborting|not well typed|cannot assign|unknown command", text, re.I
    ):
        return "unknown"
    if re.findall(r"^(LIVE|COMPLETE) *$", text, re.M) != ["LIVE", "COMPLETE"]:
        return "unknown"
    props = re.findall(r"^-- specification\s+(.*?) +is (true|false) *$", text, re.M)
    if props != [("G !v3_created", "false")]:
        if not props and f"-- no counterexample found with bound {k} and no loop" in text:
            return "unconfirmed"
        return "unknown"
    if re.findall(r"-> State: (\d+\.\d+) <-", text) != [f"1.{i}" for i in range(1, k + 2)]:
        return "unknown"
    if not re.search(r"^\s*object_[0-9]+ = TRUE\s*$", text, re.M):
        return "unknown"
    return "present"


def prepare(root, out, short=False):
    depth = 12 if short else 32
    out.mkdir()
    previous = load(root / "combine/initial.json")
    configured = {x["id"]: x for x in load(root / "invariants/records.json")}
    selected = [x["id"] for x in previous if x["existence"] == "unknown"]
    if len(selected) != 11:
        raise ValueError("selection drift")
    if short:
        pending = load(root / "followup/detail.json")
        selected = [i for i in selected if pending[str(i)]["status"] == "unknown"]
        validate(set(selected) == {238, 343}, "different final retry set")
    for i in selected:
        f = root / "invariants" / f"{i}.smv"
        validate(digest(f) == configured[i]["model"], "SMV drift")
        shutil.copyfile(f, out / f.name)
    for tag, goal in [("normal", "present"), ("skip", "unconfirmed")]:
        rc = subprocess.run(
            ["NuSMV", "-int"],
            input=request(depth),
            cwd=root / "invariants" / tag,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=90,
        )
        (out / f"{tag}.log").write_bytes(rc.stdout)
        validate(activation(rc.stdout, rc.returncode, depth) == goal, "bad control " + tag)
    (out / "commands").write_bytes(request(depth))
    (out / "order").write_text(
        "".join(f"{i}\n" for i in sorted(selected, key=lambda j: configured[j]["size"]))
    )
    with (out / "SHA256SUMS").open("x") as f:
        for p in [out / "commands", out / "order", *sorted(out.glob("*.smv"))]:
            print(digest(p), "", p.name, file=f)
    with tarfile.open(out / "input.tar.gz", "x:gz") as t:
        for p in [out / "commands", out / "order", out / "SHA256SUMS", *sorted(out.glob("*.smv"))]:
            t.add(p, arcname=p.name)
    print(digest(out / "SHA256SUMS"))


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:3]), short=sys.argv[3:] == ["--short"])
