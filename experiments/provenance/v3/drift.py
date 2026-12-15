"""Inspect only compiler changes. No security predicates on the public cohort."""

import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from cohort_v3 import bound_file, digest, lines, reconstruct


def compare(old, root, cohort, before, after):
    rows = lines(cohort / "rows.jsonl")
    changes = []
    for i, files, name, prior in reconstruct(old, root):
        row = rows[i]
        if row["change"] != "changed":
            continue
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for n, f in files.items():
                shutil.copyfile(f, d / n)
            out = []
            for binary, label, expected in [
                (before, "prior", prior["extended"]),
                (after, "current", row),
            ]:
                cmd = [binary, "compile", "./" + name, "--output", label + ".smv"]
                if row["mode"] == "extended":
                    cmd.append("--no-job-limit")
                subprocess.run(cmd, cwd=d, capture_output=True, check=True, preexec_fn=bound_file)
                if digest(d / (label + ".smv")) != expected["sha"]:
                    raise ValueError("wrong version")
                out.append(json.loads((d / (label + ".smv.map.json")).read_text()))
            a, b = out
            diags = lambda m: Counter(x["code"] for x in m["ir"]["diagnostics"])
            if len(a["ir"]["jobs"]) != len(b["ir"]["jobs"]):
                raise ValueError("jobs changed")
            changed = Counter()
            for j, k in zip(a["ir"]["jobs"], b["ir"]["jobs"], strict=True):
                for x, y in zip(j["steps"], k["steps"], strict=True):
                    if x["operations"] != y["operations"]:
                        changed["different-operations"] += 1

                        def op_types(step):
                            return ",".join(
                                o.get("kind", o.get("type", next(iter(o))))
                                for o in step["operations"]
                            )

                        changed[op_types(x) + "->" + op_types(y)] += 1
            changes.append(
                dict(
                    id=i,
                    add=dict(diags(b) - diags(a)),
                    dropped=dict(diags(a) - diags(b)),
                    operations=dict(changed),
                    objects=[len(m["objects"]) for m in out],
                )
            )
    return changes


if __name__ == "__main__":
    print(json.dumps(compare(*(Path(x).resolve() for x in sys.argv[1:]))))
