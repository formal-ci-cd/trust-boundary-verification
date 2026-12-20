"""One mode per process. The v72 flags are scoped to this one invocation."""

import argparse
from pathlib import Path
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v72"))
import run

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ["binary", "store", "dest"]:
        p.add_argument(name, type=Path)
    p.add_argument("mode", choices=["static", "query", "producer", "external"])
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    a.scenarios = None
    if a.mode != "static":
        run.scan.FLAGS = [*run.scan.FLAGS, "--abstract-cache-dirs"]
    if a.mode in ("producer", "external"):
        run.scan.FLAGS.extend(["--path-model", a.mode])
    run.main(a)
