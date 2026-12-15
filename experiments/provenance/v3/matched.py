"""Check reused model inputs with the same compiler and same flags except priority."""

import sys
import subprocess
import shutil
from pathlib import Path
from cohort_v3 import reconstruct, digest, load, bound_file
from consistency_audit import validate
from levels import save
from structure_v2 import REQUEST
from edge import sha
from xeon_audit import long_run

PINS = {
    "compact": "967ce5e837aaa111322d94e686517c53616e06a322e11ffb439eedcc8047ec32",
    "constrain": "9ccdb9e93e977098acb6be68129d26d4e4d61dcf4af22cdb0a300814386aac02",
}


def prepare(old, root):
    src = root / "objects"
    dest = root / "matched"
    dest.mkdir()
    for i, files, primary, _ in reconstruct(old, root):
        if i != 238:
            continue
        for f, path in files.items():
            shutil.copyfile(path, dest / f)
        for mode, h in PINS.items():
            name = mode + ".smv"
            subprocess.run(
                [
                    src.resolve(),
                    "compile",
                    "./" + primary,
                    "--output",
                    name,
                    "--share-cache-save-guards",
                    "--no-job-limit",
                    "--" + mode + "-cache-priority",
                ],
                cwd=dest,
                capture_output=True,
                check=True,
                preexec_fn=bound_file,
            )
            validate(digest(dest / name) == h, "different input " + mode)
            print(mode, h)


def result(root):
    validate(
        digest(root / "objects")
        == load(Path(__file__).with_name("compatibility.json"))["compiler"],
        "wrong compiler",
    )
    report = dict(compiler=digest(root / "objects"), query=sha(REQUEST), trials={})
    for mode, h in PINS.items():
        src = root / "matched" / (mode + ".smv")
        validate(digest(src) == h, "rebuild mismatch")
        data = long_run(root / ("long-trace.tgz" if mode == "compact" else "matched-trace.tgz"))
        report["trials"][mode] = dict(model=h, size=src.stat().st_size, **data)
    return report


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(*map(Path, sys.argv[2:]))
    elif sys.argv[1] == "audit":
        summary = result(Path(sys.argv[2]))
        if len(sys.argv) > 3:
            save(Path(sys.argv[3]), summary)
        else:
            validate(
                summary == load(Path(__file__).with_name("matched-results.json")),
                "measurements changed",
            )
        print(summary)
    else:
        raise ValueError("unknown trial")
