"""Recount full vs reduced BDD trials. Require paired completions for ratios."""

import hashlib
import json
import statistics
import sys
from pathlib import Path

from cross import LIMITS, PIN


def need(value, where):
    if not value:
        raise ValueError(where)


def parse(file):
    def unique(pairs):
        d = dict(pairs)
        need(len(d) == len(pairs), "duplicate")
        return d

    return json.loads(file.read_bytes(), object_pairs_hook=unique)


def join(data, prev):
    need(
        data["solver"] == prev["solver"]
        and data["prior"] == PIN
        and data["limits"] == LIMITS,
        "identity",
    )
    ids = sorted(k for k, r in prev["rows"].items() if r["full"]["status"] == "timeout")
    need(len(ids) == 5 and sorted(data["rows"]) == ids, "selection")
    ratios = {"full_first": [], "coi_first": []}
    count = {"full": 0, "coi": 0}
    table = {}
    unknown = []
    mismatch = []
    for i, k in enumerate(ids):
        old = prev["rows"][k]
        r = data["rows"][k]
        exp = old["expected"]
        need(
            exp == r["expected"]
            and r["model"] == old["model"]
            and old["totality"] == "total",
            "model",
        )
        runs = r["runs"]
        need(
            [x["mode"] for x in runs]
            == (
                ["full", "coi", "coi", "full"]
                if i < 3
                else ["coi", "full", "full", "coi"]
            ),
            "sequence",
        )
        table[k] = {}
        for j, x in enumerate(runs):
            need(
                x["ms"] > 0
                and x["rss"] >= 0
                and x["status"] in ("ok", "invalid", "timeout"),
                "trial",
            )
            if x["status"] != "ok":
                need(x["answer"] == "unknown", "unknown")
                unknown.append([k, j, x["status"]])
                continue
            count[x["mode"]] += 1
            if x["answer"] != exp:
                mismatch.append([k, j, x["answer"], exp])
        for start in [0, 2]:
            pair = runs[start : start + 2]
            tag = pair[0]["mode"] + "_first"
            if any(x["status"] != "ok" or x["answer"] != exp for x in pair):
                continue
            elapsed = {x["mode"]: x["ms"] / 1000 for x in pair}
            ratio = elapsed["full"] / elapsed["coi"]
            ratios[tag].append(ratio)
            table[k][tag] = {"seconds": elapsed, "ratio": ratio}
    median = {k: statistics.median(v) if v else None for k, v in ratios.items()}
    return {
        "completed": count,
        "invalid_or_timeout": unknown,
        "mismatch": mismatch,
        "median": median,
        "table": table,
    }


if __name__ == "__main__":
    path = Path(sys.argv[1])
    prev = Path(__file__).resolve().parents[1] / "v159/results.json"
    need(hashlib.sha256(prev.read_bytes()).hexdigest() == PIN, "prior")
    result = join(parse(path / "results.json"), parse(prev))
    p = path / "summary.json"
    if not p.exists():
        with p.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    need(parse(p) == result, "recount")
    print({k: v for k, v in result.items() if k != "table"})
