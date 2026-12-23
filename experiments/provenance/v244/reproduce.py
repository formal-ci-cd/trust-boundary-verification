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


def extended(root, b):
    v = P.parent
    cause = v / "v245"
    out = root / "outcomes"
    invoke(cause / "reasons245.py", out, b)
    invoke(cause / "reasons245.py", out, b, "--audit")
    before = read(cause / "results.json")["rows"]
    after = read(out / "results.json")["rows"]
    if before.keys() != after.keys() or len(before) != 96:
        raise ValueError("receiver control registry")
    n = 0
    for k, entry in after.items():
        if entry.keys() != before[k].keys() or len(entry) != 4:
            raise ValueError("control modes")
        for mode, row in entry.items():
            for t in ("model", "probe", "answers"):
                if row[t] != before[k][mode][t]:
                    raise ValueError((k, mode, t))
            n += len(row["answers"])
    if n != 7296:
        raise ValueError("answer inventory")
    s = root / "sample"
    d = root / "panel"
    invoke(v / "v163/pack.py", s)
    invoke(v / "v163/pack.py", s, "--audit")
    invoke(v / "v165/panel.py", s, d, b)
    invoke(v / "v165/score.py", s, d, "--publish")
    invoke(v / "v165/score.py", s, d)
    invoke(v / "v165/negative.py", s, d)
    invoke(v / "v165/details.py", s, d)
    invoke(v / "v229/recount229.py", d, "--hashes")
    expected = read(P / "panel.json")
    actual = read(d / "summary.json")
    for field in ("groups", "unknown", "mismatch"):
        if actual[field] != expected[field]:
            raise ValueError((field, "panel mismatch"))
    if actual["unknown"] or actual["mismatch"] or actual["meta"]["n"] != 1000:
        raise ValueError("unresolved panel")
    print("matched 384 receiver controls and 1000 synthetic settings", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, default=ROOT / "target/release/workflow-smv")
    ap.add_argument(
        "--full",
        action="store_true",
        help="also check 384 receiver controls and rebuild the 1000-setting panel",
    )
    args = ap.parse_args()
    b = args.binary.resolve(strict=True)
    if not shutil.which("NuSMV"):
        ap.error("NuSMV must be on PATH")
    invoke(P / "review.py", "--paired")
    invoke(P / "negative.py")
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
        flush=True,
    )
    paths = P.parent / "v246"
    witness = dest.parent / "schedules"
    invoke(paths / "paths246.py", dest, witness)
    invoke(paths / "paths246.py", dest, witness, "--audit")
    invoke(paths / "recount246.py", witness / "results.json")
    if args.full:
        extended(dest.parent, b)


if __name__ == "__main__":
    main()
