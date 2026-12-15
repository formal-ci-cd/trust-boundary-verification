"""Depth-one job entry only. Preserve disjoint status for original and specialized trials."""

import gzip
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from cohort_v3 import bound_file, digest, lines, reconstruct
from edge import COMMAND, first_edge, original, run, sha


def summarize(rows):
    if len(rows) != 478 or len({x["id"] for x in rows}) != 478:
        raise ValueError("missing or duplicate observation")
    full = [r for r in rows if "original" in r]
    answered = {"entered", "edge-only"}
    paired = [
        x for x in full if x["slice"]["status"] in answered and x["original"]["status"] in answered
    ]
    return dict(
        n=len(rows),
        slice=dict(Counter(x["slice"]["status"] for x in rows)),
        original=dict(Counter(x["original"]["status"] for x in full)),
        compared=len(paired),
        different=sum(x["original"]["status"] != x["slice"]["status"] for x in paired),
        larger=sum(x["slice"]["size"] > x["bytes"] for x in rows),
        primary_bytes=sum(x["bytes"] for x in rows),
        specialized_bytes=sum(x["slice"]["size"] for x in rows),
    )


def evaluate(binary, old, root, cohort, out):
    rows = lines(cohort / "rows.jsonl")
    if json.loads((cohort / "summary.json").read_text())["compiler"] != digest(binary):
        raise ValueError("binary mismatch")
    out.mkdir()
    with (out / "rows.jsonl").open("x") as f:
        for i, files, name, _ in reconstruct(old, root):
            item = rows[i]
            if item["id"] != i:
                raise ValueError("wrong id")
            if item["status"] != "converted":
                continue
            with tempfile.TemporaryDirectory() as td:
                wd = Path(td)
                for n, path in files.items():
                    shutil.copyfile(path, wd / n)
                args = [binary, "compile", "./" + name, "--output", "model.smv"]
                if item["mode"] != "standard":
                    args.append("--no-job-limit")
                if item["mode"] in ("compact", "shared"):
                    args += [
                        "--share-cache-save-guards",
                        "--compact-cache-priority"
                        if item["mode"] == "compact"
                        else "--share-cache-guards",
                    ]
                subprocess.run(args, cwd=wd, capture_output=True, check=True, preexec_fn=bound_file)
                model = wd / "model.smv"
                if digest(model) != item["sha"]:
                    raise ValueError("wrong generated model")
                source = model.read_text()
                entry, stats, probe = first_edge(source)
                x = dict(id=i, sha=item["sha"], bytes=item["size"], removed=stats)
                x["slice"], data = run(entry)
                (out / f"{i}.slice.gz").write_bytes(gzip.compress(data))
                if item["size"] <= 1024**2:
                    x["original"], data = run(original(source, probe))
                    (out / f"{i}.original.gz").write_bytes(gzip.compress(data))
                print(json.dumps(x), file=f, flush=True)
    s = summarize(lines(out / "rows.jsonl"))
    s.update(solver=digest(Path(shutil.which("NuSMV"))), request=sha(COMMAND))
    (out / "summary.json").write_text(json.dumps(s, indent=2) + "\n")
    print(s)


if __name__ == "__main__":
    evaluate(*(Path(x).resolve() for x in sys.argv[1:]))
