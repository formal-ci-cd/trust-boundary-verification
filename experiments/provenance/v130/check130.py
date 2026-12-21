"""Bind all three previous cohorts to the same solver answers and check selector failures."""

from pathlib import Path
import json, sys, hashlib
from collections import Counter


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def need(ok, key):
    if not ok:
        raise ValueError(key)


def run(s):
    out = s / "stage130"
    v = Path(__file__).resolve().parents[1]
    report = {}
    for family in [122, 124, 128]:
        n = str(family)
        before = s / ("stage128/prior" if family == 128 else "stage127/post/" + n)
        after = out / "repeat" / n
        ref = v / ("v" + n) / "selection.json"
        truth = read(ref)
        reference = read(
            v / ("v128/summary.json" if family == 128 else "v127/post-" + n + ".json")
        )
        need(
            sha(before / "grid/rows.json") == reference["answers"]
            and sha(ref) == reference["official"],
            n,
        )
        need(sha(before / "plan.json") == sha(after / "plan.json"), n)
        a, b = [read(d / "grid/rows.json") for d in (before, after)]
        need(a.keys() == b.keys() == read(after / "plan.json").keys(), n)
        stat = Counter()
        differences = []
        for key in a:
            k, mode = key.split("-")
            stat["conditions"] += 1
            error = truth[k][mode].get("error") == "ENOTDIR"
            flagged = "selector-parent-file" in b[key]["general"]["codes"]
            stat["selector_errors"] += error
            stat["warnings"] += flagged
            if flagged != error:
                differences.append(key)
            stat["missed"] += error and not flagged
            stat["extra"] += flagged and not error
            for part in ("general", "pair"):
                left = a[key][part]
                right = b[key][part]
                if "rejected" in left or "rejected" in right:
                    need(part == "pair" and left == right, key)
                    stat["pair_rejected"] += 1
                    continue
                stat["models"] += 1
                stat["model_changes"] += left["model"] != right["model"]
                stat["map_changes"] += left["mapping"] != right["mapping"]
                need(
                    set(right["codes"]) - {"selector-parent-file"}
                    == set(left["codes"]),
                    key,
                )
                need(left["paths"] == right["paths"], key)
                answer = right["results"]["backward"]["answer"]
                need(answer == right["results"]["sat"]["answer"], key)
                stat["changed_answers"] += left["results"]["sat"]["answer"] != answer
        report[n] = dict(
            counts=stat, differences=differences, records=sha(after / "grid/rows.json")
        )
        print(n, stat, differences[:14])
    dest = out / "summary.json"
    data = json.dumps(report, sort_keys=True, indent=2).encode() + b"\n"
    if not dest.exists():
        with dest.open("xb") as f:
            f.write(data)
    need(dest.read_bytes() == data, "records")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
