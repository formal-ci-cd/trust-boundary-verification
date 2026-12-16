"""Classify syntax following modeled receipt locations. No repository or raw command output."""

import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

from partition import digest, lines, load, objects, reconstruct, require, translate
from steps import facets


def kinds(script):
    if script.startswith("uses:"):
        return {"action"}
    labels = set()
    for line in script.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if re.search(r"(^|\s)(cat|head|tail|wc|sha256sum|shasum|cksum|diff|cmp)(\s|$)", line):
            labels.add("read")
        if re.search(r"(^|\s)(cp|mv|install|rsync)(\s|$)", line):
            labels.add("relocate")
        if re.search(r"(^|\s)(unzip|zip|tar|gzip|gunzip|zstd)(\s|$)", line):
            labels.add("archive")
        if re.search(r"(^|\s)(npm|pnpm|yarn|pip|dotnet|cargo|go|gradle|mvn)(\s|$)", line):
            labels.add("manager")
        if re.search(r"(^|\s)(ls|find|du|test|stat)(\s|$)", line):
            labels.add("existence")
        if re.search(r"(^|\s)(bash|sh|node|python3?|ruby)(\s|$)", line):
            labels.add("interpreter")
    return labels or {"other"}


def measure(binary, root, out):
    v3 = Path("outputs/provenance-v3")
    index = lines(v3 / "accepted/rows.jsonl")
    require(digest(binary) == load(root / "pins.json")["new"], "binary")
    cohort = lines(root / "rows.jsonl")
    totals = []
    for i, files, name, _ in reconstruct(Path("outputs/provenance-v2"), v3):
        info = cohort[i].get("solver", {})
        if not info.get("object"):
            continue
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for n, f in files.items():
                (d / n).write_bytes(f.read_bytes())
            m, t = translate(binary, d, name, index[i], ["--trace-object-receipts"], solver=True)
            require(
                objects.questions(m, t)[0] == (root / "object" / f"{i}.smv").read_text(),
                "not paired",
            )
            sources = {r["object"] for r in m["object_receipts"]}
            refs = [s for s in m["members"] if s["object"] in sources]
            has_named = any(s["relative_path"] for s in refs)
            material = (
                "relative"
                if has_named
                else "source"
                if any(x["source_file"] for x in refs)
                else "region"
                if refs
                else "none"
            )
            later = set()
            labels = set()
            for j, s in {(r["job"], r["step"]) for r in m["object_receipts"]}:
                for step in m["ir"]["jobs"][j]["steps"][s + 1 :]:
                    later.update(facets(step["operations"]))
                    for op in step["operations"]:
                        if op["kind"] == "Opaque":
                            labels.update(kinds(op["script"]))
                        if op["kind"] == "FileCandidate":
                            labels.add("hint")
                        if op["kind"] == "Upload" or (op["kind"] == "Cache" and op["save"]):
                            labels.add("resave")
            totals.append(
                {
                    "named": bool(info["member"]),
                    "material": material,
                    "later": sorted(later),
                    "labels": sorted(labels),
                }
            )
    counts = {}
    for group in ("with", "without"):
        rows = [r for r in totals if r["named"] == (group == "with")]
        counts[group] = {
            "inputs": len(rows),
            "inventory": Counter(r["material"] for r in rows),
            "ir": Counter(k for r in rows for k in r["later"]),
            "lexical": Counter(k for r in rows for k in r["labels"]),
        }
    out.write_text(json.dumps(counts, indent=2, sort_keys=True) + "\n")
    print(counts)


if __name__ == "__main__":
    measure(*(Path(x).resolve() for x in sys.argv[1:]))
