"""Decompose the negatives. Optional comparison to earlier, external run folders."""

import sys
import zipfile
from collections import Counter
from pathlib import Path

from panel import NAMES, STAGES, dump, load_index, need, read
from score import project


def earlier(base, f, k):
    paths = {
        "two_writers": ("157", "models"),
        "two_readers": ("161", ""),
        "three_writers": ("162", ""),
    }
    v, sub = paths.get(f, ("156/after", ""))
    root = base / ("provenance-v" + v)
    old = read((root / "rows.json").read_bytes())[k]
    a = old.get("answers", old.get("result"))
    if f == "cache":
        out = {"save": a["created"], "transfer": a["seen"]}
    elif f == "sequential":
        out = {"p2": a[STAGES[2]], "write": a[STAGES[3]]}
    elif f == "two_writers":
        out = {x: a[x] for x in ("a", "b", "p2", "write")}
    elif f == "two_readers":
        out = {
            "p2": a["any"],
            "write": a["write"],
            "report": a["report"],
            "review": a["review"],
        }
    else:
        out = {
            "p2": a["p2"],
            "write": a["write"],
            "routes": sorted(
                n for n, v in a.items() if v and n.startswith(("report_", "review_"))
            ),
        }
    return root / sub / k, out


def detail(src, d, base=None):
    idx = load_index(src)
    data = read((d / "audited.json").read_bytes())
    need(data.keys() == idx.keys(), "coverage")
    origin = read((src / "author.json").read_bytes())
    hist = Counter()
    delta = Counter()
    groups = {}
    perm = {}
    for k, v in data.items():
        row = idx[k]
        f = row["family"]
        if "unknown" in v:
            hist["unknown"] += 1
            continue
        a = v["answers"]
        if base:
            prev, old = earlier(base, f, origin[k]["original"])
            with zipfile.ZipFile(d / (k + ".zip")) as z:
                need(all(z.read(n) == (prev / n).read_bytes() for n in NAMES), k)
                delta["inputs"] += 1
                for name in ("pair.smv", "pair.smv.map.json"):
                    delta[name] += z.read(name) == (prev / name).read_bytes()
                delta["answer_sets"] += old == project(a, f)
        if f == "two_readers":
            perm.setdefault(row["group"], []).append(a)
        if row["control"] or f == "cache":
            continue
        mask = "".join(str(int(a[n])) for n in ("start", "save", "p2", "write"))
        need("01" not in mask, "stage order")
        hist[mask] += 1
        groups.setdefault(f, Counter())[mask] += 1
    changes = sum(len(v) == 2 and v[0] != v[1] for v in perm.values())
    result = {
        "stages": hist,
        "profiles": groups,
        "controls": sum(len(v) == 2 for v in perm.values()),
        "changes": changes,
    }
    for file, value in [("stages.json", result), ("comparison.json", delta)]:
        if not value:
            continue
        path = d / file
        if path.exists():
            need(read(path.read_bytes()) == value, file)
        else:
            dump(path, value)
        print(value)


if __name__ == "__main__":
    detail(*map(Path, sys.argv[1:]))
