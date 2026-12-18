"""Materialize just the frozen, inert synthetic workflows for the static tools."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from design import put, sha


def main(a):
    spec = json.loads((a.root / "design.json").read_bytes())
    if (
        sha(a.root / "design.json")
        != "7b784d0ca1c9756d52e4fb6c9cafe8418b9c55a6b748240f6c2bb66ac0a7e240"
    ):
        raise ValueError("wrong corpus")
    groups = {}
    index = {}
    for key, row in spec.items():
        p = a.root / key / "input.yml"
        if sha(p) != row["inputs"]["input.yml"]:
            raise ValueError(key)
        token = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        groups.setdefault(token, p)
        if groups[token].read_bytes() != p.read_bytes():
            raise ValueError("collision")
        index[key] = {"id": token, "sha": sha(p)}
    a.dest.mkdir()
    (a.dest / "codeql").mkdir()
    (a.dest / "zizmor").mkdir()
    for n, (token, p) in enumerate(sorted(groups.items())):
        d = a.dest / "inputs" / str(n % 2) / token / ".github/workflows"
        d.mkdir(parents=True)
        shutil.copyfile(p, d / "input.yml")
    put(a.dest / "index.json", index)
    print(len(index), len(groups), sha(a.dest / "index.json"))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("dest", type=Path)
    main(p.parse_args())
