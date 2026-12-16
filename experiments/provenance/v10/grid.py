"""Independent permission table. Generates inert controls; no compiler or solver."""

import hashlib
import json
import sys
from collections import Counter
from itertools import product
from pathlib import Path

MODES = (None, "read", "write", "write-only", "none")
ALLOW = {"read": "r", "write": "rw", "write-only": "w", "none": ""}
BASE = "dc9334e9d6954e85d19e037c18ae7d945cae5cabe9fb4a97b7aa99dea3071542"


def apply(files, workflow, jobs, second=False):
    changed = {}
    seen = set()
    for name, text in files.items():
        if name.endswith(".yml") and (not second or name == "1.yml"):
            if workflow:
                assert text.count("\njobs:\n") == 1
                text = text.replace("\njobs:\n", f"\ncache-mode: {workflow}\njobs:\n")
            for i, v in jobs.items():
                mark = f"  task{i}:\n"
                if mark in text and v:
                    assert text.count(mark) == 1 and i not in seen
                    text = text.replace(mark, mark + f"    cache-mode: {v}\n")
                    seen.add(i)
        changed[name] = text
    if seen != {i for i, v in jobs.items() if v}:
        raise ValueError("missed job")
    return changed


def build(path, out):
    if hashlib.sha256(path.read_bytes()).hexdigest() != BASE:
        raise ValueError("prior")
    prior = json.loads(path.read_text())
    grid = []
    for cut in [0, 1]:
        source = prior[f"CC-{cut}-forward-write"]["a"]
        trusted = ["write"] + (["read"] * 2 if cut else ["write"] * 2)
        for top, *levels in product(MODES, repeat=4):
            modes = [j or top or t for j, t in zip(levels, trusted, strict=True)]
            allowed = [op in ALLOW[modes[j]] for j, op in [(0, "w"), (1, "r"), (1, "w"), (2, "r")]]
            length = next((i for i, v in enumerate(allowed) if not v), 4)
            grid.append(
                {
                    "files": apply(source, top, dict(enumerate(levels))),
                    "cut": cut,
                    "length": length,
                    "parameters": [top, *levels],
                }
            )
    pairs = []
    for key, row in prior.items():
        word, cut, _, _ = key.split("-")
        cut = int(cut)
        if not cut or "C" not in word[cut:]:
            continue
        jobs = {
            j: ("write" if word[j - 1] == "C" else "write-only")
            for j in range(cut, len(word))
            if word[j] == "C"
        }
        for case, top, overrides in (
            ("base", None, {}),
            ("workflow", "write", {}),
            ("jobs", None, jobs),
        ):
            r = {**row, **{s: apply(row[s], top, overrides, True) for s in ("a", "b")}}
            if case == "base":
                if r != row:
                    raise ValueError("base changed")
                r["expect"] = dict.fromkeys(row["expect"], False)
            pairs.append({"key": key, "case": case, "row": r})
    if (len(grid), len(pairs)) != (1250, 216):
        raise ValueError("cohort")
    out.mkdir()
    for name, rows in (("grid", grid), ("pairs", pairs)):
        f = out / (name + ".json")
        f.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")
        print(name, len(rows), hashlib.sha256(f.read_bytes()).hexdigest())
    print(Counter((r["cut"], r["length"]) for r in grid))


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
