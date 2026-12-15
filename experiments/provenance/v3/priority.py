"""Two structural trials with constraint-based epoch selection, retaining every transition."""

import gzip
import shutil
import subprocess
import sys
from pathlib import Path

from cohort_v3 import bound_file, digest, lines, load, reconstruct
from edge import COMMAND, first_edge, original, sha


def run(old, root, binary, dest):
    tests = load(root / "constraint-twins/summary.json")
    if (
        tests["compiler"] != digest(binary)
        or not tests["constrained"]
        or len(tests["cases"]) != 24
        or any(x["status"] != "match" for x in tests["cases"])
    ):
        raise ValueError("failed selection controls")
    prior = load(old / "twins/summary.json")
    for a, b in zip(prior["cases"], tests["cases"], strict=True):
        for field in ("selector", "newer", "replaced", "origin", "expected", "answers"):
            if a[field] != b[field]:
                raise ValueError("different selection or outcome")
    dest.mkdir()
    previous = lines(root / "accepted/rows.jsonl")
    for i, files, name, _ in reconstruct(old, root):
        if i not in (238, 328):
            continue
        d = dest / str(i)
        d.mkdir()
        for n, f in files.items():
            shutil.copyfile(f, d / n)
        subprocess.run(
            [
                binary,
                "compile",
                "./" + name,
                "--output",
                "source.smv",
                "--constrain-cache-priority",
                "--share-cache-save-guards",
                *(["--no-job-limit"] if i == 238 else []),
            ],
            cwd=d,
            capture_output=True,
            check=True,
            preexec_fn=bound_file,
        )
        source = (d / "source.smv").read_text()
        if "cache_max_" not in source:
            raise ValueError("new encoding not used")
        _, _, probe = first_edge(source)
        full = original(source, probe).encode()
        (d / "model.smv.gz").write_bytes(gzip.compress(full, mtime=0))
        print(
            i,
            "previous",
            previous[i]["size"],
            "source",
            len(source),
            "with probe",
            len(full),
            sha(full),
            "request",
            sha(COMMAND),
            flush=True,
        )


if __name__ == "__main__":
    run(*(Path(f).resolve() for f in sys.argv[1:]))
