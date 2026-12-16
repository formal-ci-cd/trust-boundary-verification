"""Partition the 44 models with object but no named-member receipt. No risk predicates."""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from cohort import digest, lines, load, objects, reconstruct, require, translate
from steps import facets


def check(binary, work):
    prev = Path("outputs/provenance-v3")
    config = lines(prev / "accepted/rows.jsonl")
    rows = lines(work / "rows.jsonl")
    require(digest(binary) == load(work / "pins.json")["new"], "compiler")
    result = []
    for i, files, name, _ in reconstruct(Path("outputs/provenance-v2"), prev):
        info = rows[i].get("solver", {})
        if not info.get("object") or info["member"]:
            continue
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for n, f in files.items():
                (d / n).write_bytes(f.read_bytes())
            m, text = translate(
                binary, d, name, config[i], ["--trace-object-receipts"], solver=True
            )
            require(
                objects.questions(m, text)[0] == (work / "object" / f"{i}.smv").read_text(),
                "different observation",
            )
            refs = m["object_receipts"]
            origins = {x["object"] for x in refs}
            types = {o["cache"] for o in m["objects"] if o["id"] in origins}
            members = [s for s in m["members"] if s["object"] in origins]
            slot = (
                "named"
                if any(s["relative_path"] for s in members)
                else "root-only"
                if members
                else "no-member"
            )
            flags = set()
            for j, k in {(r["job"], r["step"]) for r in refs}:
                for step in m["ir"]["jobs"][j]["steps"][k + 1 :]:
                    flags.update(facets(step["operations"]))
            medium = "mixed" if len(types) > 1 else "cache" if True in types else "artifact"
            result.append(
                {
                    "id": i,
                    "origins": len(origins),
                    "member": slot,
                    "medium": medium,
                    "read": "read" in flags,
                    "opaque": "opaque" in flags,
                    "copy": "copy" in flags,
                }
            )
    require(len(result) == 44, "cohort changed")
    (work / "gaps.json").write_text(json.dumps(result, indent=2))
    summary = Counter((r["medium"], r["member"], r["read"], r["copy"], r["opaque"]) for r in result)
    print(summary)


if __name__ == "__main__":
    check(*(Path(x).resolve() for x in sys.argv[1:]))
