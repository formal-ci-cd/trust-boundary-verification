"""Run one mode in a fresh process with the same harness and reference policy as v72."""

import argparse, sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v72"))
import run

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ["binary", "store", "dest"]:
        p.add_argument(name, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--abstract-cache-dirs", action="store_true")
    a = p.parse_args()
    a.scenarios = None
    if a.abstract_cache_dirs:
        run.scan.FLAGS = [*run.scan.FLAGS, "--abstract-cache-dirs"]
    run.main(a)
