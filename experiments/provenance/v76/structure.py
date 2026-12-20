"""Compare like-for-like conversion and hierarchy expansion. No safety verdicts."""

from collections import Counter
from pathlib import Path
import sys
from recheck import read, sha, V, require
from evaluate import emit


def selected(r):
    return "composite" if r.get("composite", {}).get("status") == "flat" else "plain"


def main(before, after):
    old = read(V / "v74/summary.json")
    new = read(after / "summary.json")
    out = {}
    for mode in ("static", "query", "producer", "external"):
        roots = [before / mode, after / mode]
        trial = []
        for root, summary in zip(roots, [old, new]):
            path = root / "results.json"
            require(sha(path) == summary["trials"][mode], "cohort")
            data = read(path)
            require(
                data["binary"] == summary["binary"] and data["solver"] == old["solver"],
                "version",
            )
            trial.append(data["rows"])
        left, right = trial
        require(left.keys() == right.keys() and len(left) == 1000, "rows")
        counts = Counter()
        for key in left:
            rows = left[key], right[key]
            require(rows[0].keys() == rows[1].keys(), "arms")
            for arm in rows[0]:
                require(
                    read(roots[0] / key / arm / "trial.json")["flags"]
                    == read(roots[1] / key / arm / "trial.json")["flags"],
                    "flags",
                )
            a, b = map(selected, rows)
            l, r = rows[0][a], rows[1][b]
            counts["selected_changed"] += a != b
            counts["status_changed"] += l["status"] != r["status"]
            counts["before_flat"] += l["status"] == "flat"
            counts["after_flat"] += r["status"] == "flat"
            if r["status"] != "flat":
                continue
            counts["model_changed_among_common"] += (
                l["status"] == "flat" and l["model"] != r["model"]
            )
            mapping = roots[1] / key / b / "model.smv.map.json"
            require(sha(mapping) == r["mapping"], "map")
            tags = {v["code"] for v in read(mapping)["ir"]["diagnostics"]}
            for t in ["path-equality-domain", "path-comparison-unexpressed"]:
                counts[t] += t in tags
        out[mode] = counts
        print(mode, dict(counts))
    emit(after / "structure.json", out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
