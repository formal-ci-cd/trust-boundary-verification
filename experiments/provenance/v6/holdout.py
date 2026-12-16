"""Partition by hashed repository rank and exact blob. Offline syntax research only."""

import csv
import gzip
import json
import sys
from pathlib import Path

from long_order import check, read, sha

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sample import choose, extract_by_hash
from structure import SELECTION


def split(out):
    base = Path("outputs/provenance-study-v1")
    data = base / "archive"
    previous = read(base / "selection.json")
    check(
        sha(base / "selection.json") == SELECTION
        and sha(data / "workflows.csv.gz") == previous["metadata_sha256"],
        "metadata",
    )
    with gzip.open(data / "workflows.csv.gz", "rt", newline="") as stream:
        pop, ordered = choose(csv.DictReader(stream), previous["population"])
    check(pop == len(ordered) == 52955 and ordered[:500] == previous["sample"], "population")
    blocked = {x["sha256"] for x in ordered[:500]}
    blocked.update(p.stem for p in Path("outputs/provenance-v2/files").glob("*.yml"))
    blocked.update(sha(p) for p in Path("outputs/provenance-v3/calls").glob("*/*.y*ml"))
    selected = []
    seen = set()
    overlap = dup = 0
    for entry in ordered[500:]:
        h = entry["sha256"]
        if h in blocked:
            overlap += 1
        elif h in seen:
            dup += 1
        else:
            selected.append(entry)
            seen.add(h)
        if len(selected) == 500:
            break
    check(
        len(selected) == len(seen) == 500
        and len({x["rank"] for x in ordered[:500] + selected}) == 1000,
        "overlap",
    )
    out.mkdir()
    f = out / "selection.json"
    f.write_text(
        json.dumps(
            {
                "population": pop,
                "metadata_sha256": sha(data / "workflows.csv.gz"),
                "sample": selected,
            },
            indent=2,
        )
    )
    stats = {
        "source": SELECTION,
        "blocked": len(blocked),
        "collision_dev": overlap,
        "collision_test": dup,
        "selected": len(selected),
        "selection": sha(f),
    }
    print(stats, flush=True)
    extract_by_hash(data / "workflows.tar.gz", seen, out / "files")
    stats["missing"] = len(seen)
    (out / "counts.json").write_text(json.dumps(stats, indent=2) + "\n")
    check(not seen, "archive incomplete, do not replace")


if __name__ == "__main__":
    split(Path(sys.argv[1]))
