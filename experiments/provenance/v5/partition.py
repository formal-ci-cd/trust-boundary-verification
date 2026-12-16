"""Classify represented evidence, without interpreting repository names or commands."""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v4"))
from cohort import digest, lines, load, objects, reconstruct, require, translate


def measure(binary, work, out):
    root = Path("outputs/provenance-v3")
    index = lines(root / "accepted/rows.jsonl")
    require(digest(binary) == load(work / "pins.json")["new"], "compiler")
    data = lines(work / "rows.jsonl")
    results = []
    for i, files, name, _ in reconstruct(Path("outputs/provenance-v2"), root):
        old = data[i].get("solver", {})
        if not old.get("object"):
            continue
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for n, f in files.items():
                (d / n).write_bytes(f.read_bytes())
            m, t = translate(binary, d, name, index[i], ["--trace-object-receipts"], solver=True)
            require(
                objects.questions(m, t)[0] == (work / "object" / f"{i}.smv").read_text(),
                "instrumentation",
            )
            origins = {r["object"] for r in m["object_receipts"]}
            features = Counter()
            for o in m["objects"]:
                if o["id"] not in origins:
                    continue
                members = [s for s in m["members"] if s["object"] == o["id"]]
                if not members:
                    kind = "no-member"
                elif any(s["relative_path"] for s in members):
                    kind = "relative"
                elif any(s["source_file"] for s in members):
                    kind = "source-backed-root"
                else:
                    kind = "region"
                patterns = o["patterns"]
                shape = (
                    "multi"
                    if len(patterns) > 1
                    else "glob"
                    if any(any(c in p for c in "*?[") for p in patterns)
                    else "trailing"
                    if patterns and patterns[0].endswith("/")
                    else "literal"
                )
                mode = "cache" if o["cache"] else "artifact"
                features[f"{mode}/{kind}/{shape}"] += 1
            results.append({"id": i, "named": bool(old["member"]), "features": features})
    require(len(results) == 50, "subjects")
    out.write_text(json.dumps(results, indent=2))
    for flag in [True, False]:
        a = [x for x in results if x["named"] == flag]
        print(len(a), Counter(k for x in a for k in x["features"]))
        print(sum([x["features"] for x in a], Counter()))


if __name__ == "__main__":
    measure(*(Path(x).resolve() for x in sys.argv[1:]))
