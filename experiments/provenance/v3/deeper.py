"""Post-hoc check for entry after preparatory transitions on the ORIGINAL models."""

import gzip
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cohort_v3 import bound_file, digest, lines, reconstruct
from edge import first_edge, original, sha

COMMAND = b"""read_model -i model.smv
go_bmc
check_ltlspec_bmc_onepb -p "G !v3_entered" -k 8 -l X
quit
"""


def classify(raw):
    text = raw.decode(errors="replace").replace("NuSMV > ", "")
    if re.search(r"error|\bundefined\b|aborting|not well typed|cannot assign", text, re.I):
        return "diagnostic"
    if (
        "-- no counterexample found with bound 8 and no loop" in text
        and "-- specification" not in text
    ):
        return "no-witness-through-8"
    if not re.search(r"^-- specification\s+G !v3_entered\s+is false\s*$", text, re.M):
        return "incomplete"
    blocks = re.split(r"-> State: 1\.(\d+) <-", text)
    if list(map(int, blocks[1::2])) != list(range(1, 10)):
        return "trace-missing"
    for depth, part in enumerate(blocks[2::2]):
        if re.search(r"^\s*pc_j\d+ = s0\s*$", part, re.M):
            if depth < 2:
                raise ValueError("inconsistent with depth 1")
            return depth
    return "incomplete"


def run(binary, old, root, out):
    selected = {
        r["id"]: r for r in lines(root / "edges/rows.jsonl") if r["slice"]["status"] == "edge-only"
    }
    reports = {}
    out.mkdir()
    for i, files, name, _ in reconstruct(old, root):
        if i not in selected:
            continue
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            for filename, f in files.items():
                shutil.copyfile(f, folder / filename)
            args = [binary, "compile", "./" + name, "--output", "plain.smv"]
            if i == 444:
                args += ["--no-job-limit", "--share-cache-save-guards", "--share-cache-guards"]
            subprocess.run(args, cwd=folder, capture_output=True, check=True, preexec_fn=bound_file)
            if digest(folder / "plain.smv") != selected[i]["sha"]:
                raise ValueError("different SMV")
            full = (folder / "plain.smv").read_text()
            _, _, probe = first_edge(full)
            (folder / "model.smv").write_text(original(full, probe))
            try:
                p = subprocess.run(
                    [shutil.which("NuSMV"), "-int"],
                    cwd=folder,
                    input=COMMAND,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    timeout=90,
                )
                (out / f"{i}.gz").write_bytes(gzip.compress(p.stdout))
                reports[str(i)] = dict(
                    log=sha(p.stdout),
                    result=classify(p.stdout) if p.returncode == 0 else "process-error",
                )
            except subprocess.TimeoutExpired:
                reports[str(i)] = dict(result="timeout")
    if len(reports) != 6:
        raise ValueError("different population")
    (out / "results.json").write_text(json.dumps(reports, indent=2))
    print({k: v["result"] for k, v in reports.items()})


if __name__ == "__main__":
    run(*(Path(x).resolve() for x in sys.argv[1:]))
