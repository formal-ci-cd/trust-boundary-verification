"""Compare after collapsing the old observers within the exact same input triple."""

import csv
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from reference155 import REFERENCE, check, corpus, record, sha


def compare(z, d):
    frozen = corpus(z)
    with zipfile.ZipFile(z) as archive:
        observations = list(
            csv.DictReader(
                archive.read("observations.csv").decode("utf-8-sig").splitlines()
            )
        )
    old = defaultdict(list)
    for row in observations:
        old[row["scenario"]].append(row)
    new = dict(map(json.loads, (d / "confirmed/rows.jsonl").read_text().splitlines()))
    check(old.keys() == new.keys() == frozen.keys(), "coverage")
    transitions = defaultdict(Counter)
    added = []
    distinct = {}
    for key, rows in old.items():
        model = new[key]["model"]
        actual = new[key]["bdd"]
        check(distinct.setdefault(model, actual) == actual, "repeated model")
        for i, stage in enumerate(["origin", "saved", "placed", "write"]):
            before = max(r[stage] for r in rows)
            transitions[stage][before + "->" + actual[i]] += 1
            if stage == "placed" and before == "0" and actual[i] == "1":
                raw, _, _, _ = frozen[key]
                check(
                    len(rows) == 1
                    and "object_0:sample.txt" in json.loads(rows[0]["options"]),
                    "member",
                )
                check(
                    b"if: false\n        run:" in raw[0]
                    and b"echo 'green' > container/sibling.txt" in raw[0],
                    "other file",
                )
                check(new[key]["witness"][0] == "object_0", "origin")
                added.append(key)
    check(len(added) == 8, "added")
    return {
        "transitions": transitions,
        "distinct_models": len(distinct),
        "distinct_model_positives": sum(v[2] == "1" for v in distinct.values()),
        "sibling_only": sorted(added),
    }


def failed_environment(d):
    first = d / "reference.json"
    second = d / "xeon.json"
    check(
        sha(first.read_bytes())
        == "738f815ce80ffabc5c8e3d2bae9f85367f7f6c1864793da8d994dba8983cc0b5"
        and sha(second.read_bytes()) == REFERENCE,
        "input versions",
    )
    a, b = json.loads(first.read_bytes()), json.loads(second.read_bytes())
    check(a.keys() == b.keys(), "same rows")
    changes = Counter()
    for k in a:
        for field in ("hashes", "flags", "media", "generator"):
            check(a[k][field] == b[k][field], "different input")
        if a[k]["expected"] != b[k]["expected"]:
            check(a[k]["generator"] == "opaque", "unexpected change")
            changes[a[k]["expected"] + "->" + b[k]["expected"]] += 1
    return changes


if __name__ == "__main__":
    root = Path(sys.argv[2])
    result = compare(Path(sys.argv[1]), root)
    if "--initial" in sys.argv:
        print("discarded Mac labels", failed_environment(root))
    print(result)
    if "--save" in sys.argv:
        record(Path(__file__).parent / "delta.json", result)
    else:
        check(
            result == json.loads((Path(__file__).parent / "delta.json").read_text()),
            "delta",
        )
