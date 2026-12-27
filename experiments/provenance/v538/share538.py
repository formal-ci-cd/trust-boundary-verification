"""Check cache expression sharing by reversing DEFINE substitution, before measuring structure only."""

import re
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

from archive538 import check, pairs, save
from structural538 import select

GUARD = rb"cache_(?:save_)?guard_[0-9]+"
DEF = re.compile(rb"  (" + GUARD + rb") := (.*);\n")
REF = re.compile(rb"\b" + GUARD + rb"\b")


def expanded(source, compressed):
    macro = {}
    for line in compressed.open("rb"):
        m = DEF.fullmatch(line)
        if m:
            check(m[1] not in macro, "duplicate declaration")
            macro[m[1]] = m[2]
    if not macro:
        return (pairs.sha(source) == pairs.sha(compressed), 0)
    pending = set()

    @lru_cache(None)
    def expand(token):
        check(token not in pending and token in macro, "cycle or missing name")
        pending.add(token)
        value = REF.sub(lambda m: expand(m[0]), macro[token])
        pending.remove(token)
        return value

    with source.open("rb") as ref, compressed.open("rb") as compact:
        for line in compact:
            if DEF.fullmatch(line):
                continue
            base = ref.readline()
            if line == base:
                continue
            if REF.sub(lambda m: expand(m[0]), line) != base:
                return False, len(macro)
        return not ref.read(1), len(macro)


def size(path):
    return path.stat().st_size if path.exists() else 0


def run(folder, original, b, dest):
    dest.mkdir(mode=0o700)
    _, selected = select(folder)
    previous = pairs.read(original / "private.json")
    check(len(selected) == len(previous) == 100, "sample size")
    totals = Counter()
    records = []
    for i, (names, bundle) in enumerate(selected):
        root = original / f"{i:03d}-coedit"
        orig = root / "model.smv"
        ref = previous[i]
        check(
            ref["inputs"] == [bundle[n][1] for n in names]
            and ref["support"] == {k: v[1] for k, v in bundle.items()},
            "identity",
        )
        old = ref["results"][1]["status"]
        if not orig.exists():
            check((root / "compile.log").is_file(), "unfinished default arm")
            totals["rejected"] += 1
            continue
        d = dest / f"{i:03d}"
        check(
            all(pairs.sha(root / Path(n).name) == h for n, (p, h) in bundle.items()),
            "input mismatch",
        )
        r = pairs.compile_pair(
            b, d, names, bundle, ["--share-cache-guards", "--share-cache-save-guards"]
        )
        model = d / "model.smv"
        check(model.is_file(), "shared compilation")
        same, definitions = expanded(orig, model)
        totals[r["status"]] += 1
        totals["expanded_equal" if same else "unproven"] += 1
        totals["with_definitions" if definitions else "no_definitions"] += 1
        check(r["status"] != "flat" or r["runs"] == 2, "run count")
        records.append([size(orig), size(model), definitions, same, old, r["status"]])
        if i % 10 == 0:
            print(i, totals, flush=True)
    save(
        dest / "aggregate.json",
        {"totals": totals, "rows": sorted(records), "compiler": pairs.sha(b)},
    )


if __name__ == "__main__":
    run(*[Path(p).resolve() for p in sys.argv[1:]])
