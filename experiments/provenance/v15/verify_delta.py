"""Rebuild and compare the compiled bases. Report old answers only for identical queries."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "v14"))
from replicate import compare

# isort: split
from records import lines
from study import check, read, sha


def differences(a, b):
    files1 = {p.relative_to(a) for p in a.rglob("*.smv")}
    files2 = {p.relative_to(b) for p in b.rglob("*.smv")}
    return {
        "n": len(files1),
        "new": len(files2 - files1),
        "removed": len(files1 - files2),
        "changed": sum(sha(a / p) != sha(b / p) for p in files1 & files2),
    }


def changes(first, second):
    added = Counter()
    counts = Counter()
    for src in sorted(first.glob("*/a/model.smv.map.json")):
        key = src.parents[1].name
        stats = []
        for side in "ab":
            left = first / key / side / "model.smv.map.json"
            right = second / key / side / "model.smv.map.json"
            before, after = read(left), read(right)
            extras = after["variables"].keys() - before["variables"].keys()
            lost = before["variables"].keys() - after["variables"].keys()
            tags = set()
            for name in extras:
                m = re.fullmatch(r"file_j\d+_v([a-f0-9]+)", name)
                if m:
                    tags.add(bytes.fromhex(m[1]).decode())
            stats.append(
                (
                    bool(extras),
                    len(lost),
                    sorted(tags),
                    before.get("members") != after.get("members"),
                )
            )
        check(stats[0] == stats[1], "asymmetric")
        new, lost, tags, members = stats[0]
        added.update(tags)
        counts.update(extra_variables=int(new), removed_variables=lost, member_changes=int(members))
    return {"summary": counts, "extra_paths": added}


def run(out):
    base = out / "provenance-v6"
    middle = out / "provenance-v14/rebuilt"
    prev = out / "provenance-v8"
    prior = out / "provenance-v10/all"
    d = out / "provenance-v15"
    compare(out, d)
    result = {
        "baseline": read(d / "replication.json"),
        "intermediate": read(middle.parent / "replication.json"),
    }
    check(result["baseline"]["solver"] == result["intermediate"]["solver"], "checker")
    result["before"] = changes(base / "first", middle / "first")
    result["after"] = changes(base / "first", d / "rebuilt/first")
    result["batches"] = {}
    for label, initial, new in [
        ("simple", prev / "final", d / "main140"),
        ("unexpressed", prev / "none-final", d / "none"),
        ("layout", prev / "layout1", d / "layout"),
        ("two-files", prev / "powers", d / "sets"),
        ("permissions", prior, d / "modes"),
    ]:
        diff = differences(initial, new)
        check(diff["n"] > 0, "empty batch")
        result["batches"][label] = diff
        if label in ("two-files", "permissions"):
            for engine in ("sat", "bdd"):
                diff[engine + "_identical"] = sha(initial / engine / "SHA256SUMS") == sha(
                    new / engine / "SHA256SUMS"
                )
    result["member_identical"] = sha(d / "observed/SHA256SUMS") == sha(
        out / "provenance-v11/main/SHA256SUMS"
    )
    # The experiment's own audit also checks raw SAT/BDD answers from the repeated runs.
    sys.path.insert(0, str(root / "v8"))
    from audit import layout, original

    result["current140"] = original(prev, d / "main140")[0]
    result["current80"] = layout(prev, d / "layout")
    check(len(lines(d / "main140/results.jsonl")) == 140, "rows")
    print(
        result["before"],
        result["after"],
        result["batches"],
        result["current140"],
        result["current80"],
    )
    (d / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
