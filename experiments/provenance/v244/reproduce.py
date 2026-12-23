"""Replay the one-line comparison from source and recheck the stored judgements."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

P = Path(__file__).resolve().parent
ROOT = P.parents[2]
SERIES = P.parent / "v234"


def read(p):
    def unique(items):
        result = dict(items)
        if len(items) != len(result):
            raise ValueError("duplicate key")
        return result

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def invoke(path, *args):
    subprocess.run([sys.executable, "-B", path, *args], cwd=ROOT, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, default=ROOT / "target/release/workflow-smv")
    args = ap.parse_args()
    b = args.binary.resolve(strict=True)
    if not shutil.which("NuSMV"):
        ap.error("NuSMV must be on PATH")
    invoke(P / "review.py", "--paired")
    invoke(ROOT / "examples/receipt-timing/show.py", b)
    folder = ROOT / "outputs"
    dest = Path(tempfile.mkdtemp(dir=folder, prefix="timing-reproduction-")) / "checked"
    print(dest, flush=True)
    invoke(SERIES / "projection.py", dest, b)
    invoke(SERIES / "projection.py", dest, b, "--audit")
    prior = read(SERIES / "results.json")["rows"]
    current = read(dest / "results.json")["rows"]
    if len(prior) != 96 or current.keys() != prior.keys():
        raise ValueError("incomplete input registry")
    for key, r in current.items():
        for key2 in ("smv", "probe", "values", "observed"):
            if r[key2] != prior[key][key2]:
                raise ValueError((key, key2))
    print(
        "matches",
        len(current),
        "models",
        sum(len(r["values"]) for r in current.values()),
        "answers",
    )


if __name__ == "__main__":
    main()
