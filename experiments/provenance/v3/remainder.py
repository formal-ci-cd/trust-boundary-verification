"""Check the one bounded non-witness for the structural PC predicate with BDD."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cohort_v3 import digest, lines, reconstruct
from levels import execute, save


def verify(binary, old, root, dest):
    deeper = json.loads((root / "longer/results.json").read_text())
    rest = [int(k) for k, v in deeper.items() if v["result"] == "no-witness-through-8"]
    if len(rest) != 1:
        raise ValueError("different remainder")
    i = rest[0]
    _, files, name, _ = list(reconstruct(old, root))[i]
    dest.mkdir()
    with tempfile.TemporaryDirectory() as x:
        d = Path(x)
        for n, f in files.items():
            shutil.copyfile(f, d / n)
        subprocess.run(
            [binary, "compile", "./" + name, "--output", "model.smv"],
            cwd=d,
            check=True,
            capture_output=True,
        )
        saved = lines(root / "full2/rows.jsonl")[i]
        if saved["jobs"] != 1 or digest(d / "model.smv") != saved["sha"]:
            raise ValueError("different model")
        q = {k: f"pc_j0 = {k}" for k in ("waiting", "s0", "skipped", "done", "failed", "cancelled")}
        a = execute(d, q, shutil.which("NuSMV"))
        for file in ("probe.out", "probe.err", "request.txt"):
            shutil.copyfile(d / file, dest / file)
        save(
            dest / "summary.json",
            dict(id=i, answers=a, queries=q, sha=saved["sha"], log=digest(d / "probe.out")),
        )
        print(a)


if __name__ == "__main__":
    verify(*(Path(x).resolve() for x in sys.argv[1:]))
