"""Independent syntactic certificate for the transfer latch, including large models."""

from receipt77 import read, require, digest, emit, cases
import re, sys
from collections import Counter
from pathlib import Path


def certificate(model):
    m = read(model.with_name("model.smv.map.json"))
    objects = {r["received"] for r in m["object_receipts"]}
    require(len(objects) == len(m["object_receipts"]), "duplicates")
    initial = set()
    updates = {}
    active = None
    with model.open() as f:
        for raw in f:
            line = raw.rstrip("\n")
            if active:
                if line == "  esac;":
                    require(updates[active][-1] == "    TRUE : " + active + ";", "self")
                    updates[active].pop()
                    active = None
                else:
                    require(line.startswith("    ") and line.endswith(";"), "case")
                    updates[active].append(line)
                continue
            hit = re.fullmatch(
                r"  (init|next)\((transfer|object_receipt_\d+)\) := (.+)", line
            )
            if hit:
                kind, key, text = hit.groups()
                if kind == "init":
                    require(text == "FALSE;" and key not in initial, "init")
                    initial.add(key)
                else:
                    require(text == "case" and key not in updates, "next")
                    active = key
                    updates[key] = []
    require(
        active is None and initial == updates.keys() == objects | {"transfer"},
        "coverage",
    )
    all_terms = Counter(updates.pop("transfer"))
    require(all_terms and all(x.endswith(" : TRUE;") for x in all_terms), "not a latch")
    per_source = Counter(t for values in updates.values() for t in values)
    return all_terms == per_source


def main(root, d):
    co, work = cases(root)
    require(co == read(d / "cohort.json"), "cohort")
    guards = {i: certificate(f) for i, (f, _) in work.items()}
    emit(d / "guards.json", guards)
    hits = Counter()
    for k, row in read(d / "sites.json").items():
        p = d / "sites" / k / "out.smv.map.json"
        require(digest(p) == row["mapping"], "map")
        m = read(p)
        available = {s["site"] for s in m["received_reads"]["explicit"]}
        for s in m.get("use_sites", []):
            if s["symbol"] not in available:
                continue
            for r in m["object_receipts"]:
                if r["job"] != s["job"] or r["step"] >= s["step"]:
                    continue
                path = s.get("file")
                base = r["destination"]
                hits["comparisons"] += 1
                if not path or not base or base == ".":
                    hits["unresolved"] += 1
                elif path == base or path.startswith(base.rstrip("/") + "/"):
                    hits["same_or_child"] += 1
                else:
                    hits["other"] += 1
    emit(d / "paths.json", dict(hits))
    print(Counter(guards.values()), hits)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
