"""Recompute the paired experiment on a fresh build and verify what can be carried over."""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from records import lines
from study import PIN, check, read, sha
from synth_audit import check_log, indexed


def pair(d):
    first = d / "first"
    versions = read(first / "pins.json")
    design = d / "relay/design.json"
    check(
        versions["reports"] == sha(first / "reports.jsonl")
        and versions["design"] == sha(design) == PIN,
        "pins",
    )
    examples = read(design)
    items = indexed(first)
    check(items.keys() == examples.keys() and len(items) == 288, "pair coverage")
    for name, v in items.items():
        row = examples[name]
        wd = first / name
        for side in ("a", "b"):
            p = wd / side
            check(all((p / f).read_text() == text for f, text in row[side].items()), "source")
            check(
                sha(p / "model.smv") == v[side]["model"]
                and sha(p / "model.smv.map.json") == v[side]["mapping"],
                "translation",
            )
        check(sha(wd / "test.smv") == v["model"], "product")
        a, b = [check_log(wd, method, v[method]) for method in ("bdd", "sat")]
        check(a == b, "solver difference")
        check(
            v["status"]
            == ("vacuous" if not a["complete"] else "match" if a == row["expect"] else "mismatch"),
            "classification",
        )
    return items, versions


def compare(base, d):
    old = base / "provenance-v6"
    new = d / "rebuilt"
    before, _ = pair(old)
    after, version = pair(new)
    counters = Counter()
    for key, x in before.items():
        y = after[key]
        counters["model_changes"] += int(x["model"] != y["model"])
        counters["verdict_changes"] += int(
            (x["status"], x["bdd"]["answers"]) != (y["status"], y["bdd"]["answers"])
        )
        counters[y["status"]] += 1
        for side in ("a", "b"):
            counters["one_side_changes"] += int(x[side]["model"] != y[side]["model"])
            counters["map_changes"] += int(x[side]["mapping"] != y[side]["mapping"])
    report = {"paired": counters, "binary": version["binary"], "solver": version["solver"]}
    ref = base / "provenance-v8" / "both"
    for group in ("dev", "confirm"):
        original = ref / "bench" / group
        rerun = new / "bench" / group
        check(sha(original / "sites.jsonl") == sha(rerun / "sites.jsonl"), "locations")
        check(version["binary"] == read(rerun / "inputs.json")["compiler"], "different build")
        counts = Counter()
        for n, (a, b) in enumerate(
            zip(lines(original / "reports.jsonl"), lines(rerun / "reports.jsonl"), strict=True)
        ):
            for x in (a, b):
                for k in ("scan", "observed"):
                    if k in x:
                        x[k].pop("ms", None)
            check(a == b and b["id"] == n, "source or observation changed")
            counts["inputs"] += 1
            counts[b["scan"]["status"]] += 1
            for kind, h in b["solver"].items():
                check(
                    sha(original / kind / f"{n}.smv") == h == sha(rerun / kind / f"{n}.smv"),
                    "stale model",
                )
                counts[kind] += 1
        check(counts["inputs"] == 500, "count")
        report[group] = counts
    (d / "replication.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(report)


if __name__ == "__main__":
    compare(Path(sys.argv[1]), Path(sys.argv[2]))
