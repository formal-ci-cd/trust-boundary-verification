"""Recheck the daytime experiments in isolated Python processes from tracked data."""

import argparse
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]


def reports(paired):
    for i in (
        225,
        226,
        227,
        228,
        229,
        230,
        232,
        233,
        234,
        236,
        237,
        238,
        240,
        241,
        242,
        243,
        245,
        246,
    ):
        name = (
            "recount"
            if i <= 228
            else {237: "compare237", 242: "validate242"}.get(i, f"recount{i}")
        )
        flags = ["--paired"] if paired and i == 237 else []
        yield i, [sys.executable, "-B", str(V / f"v{i}" / (name + ".py")), *flags]


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--paired", action="store_true", help="include both CLI timing series"
    )
    p.add_argument("--details", action="store_true")
    args = p.parse_args()
    count = 0
    for i, cmd in reports(args.paired):
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
        if r.returncode != 0 or not r.stdout.strip():
            raise RuntimeError(f"v{i} {r.returncode}\n{r.stdout}\n{r.stderr}")
        count += 1
        if args.details:
            print(f"v{i}", r.stdout.strip(), flush=True)
    print("recounts", count, "paired", args.paired)


if __name__ == "__main__":
    main()
