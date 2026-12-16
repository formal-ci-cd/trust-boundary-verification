"""Cross-check representations and rediscover the expected observations from logged answers."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from relay_pairs import MULTI, PIN, decode, digest, file_oracle, load, require


def run(root):
    index = load(root / "pairinputs/index.json")
    require(
        digest(root / "pairinputs/index.json") == PIN
        and digest(root / "multiline/index.json") == MULTI,
        "inputs",
    )
    baseline = load(root / "reference/results.json")
    revised = load(root / "newpairs/results.json")
    require(index.keys() == baseline.keys() == revised.keys() and len(index) == 64, "case count")
    categories = Counter()
    for k, meta in index.items():
        a, b = baseline[k], revised[k]
        require(a == b and b["ok"], "different result")
        for wd, fixtures in [("reference", "multiline"), ("newpairs", "pairinputs")]:
            d = root / wd / k
            f = root / fixtures
            require(
                [digest(d / v / "main.yml") for v in ["a", "b"]]
                == load(f / "index.json")[k]["sha"],
                "input changed",
            )
            require(digest(d / "test.smv") == a["model"], "model")
            for side in ["a", "b"]:
                model = d / side / "model.smv"
                other = root / "reference" / k / side / "model.smv"
                require(digest(model) == digest(other), "world")
            for method in ["bdd", "sat"]:
                req = (d / (method + ".in")).read_text().splitlines()
                require(req[1] == ("go" if method == "bdd" else "go_bmc"), "solver")
                keys = re.findall(r"^  test_(\w+) := ", (d / "test.smv").read_text(), re.MULTILINE)
                require(len(keys) == 7, "queries")
                observations = decode((d / (method + ".log")).read_bytes(), keys)
                require(observations == b["answers"][method] == meta["expect"], "verdict")
        _, relay, sink, scope = k.split("-")
        values = [file_oracle(s, relay, sink) for s in ["amber", "blue"]]
        require(values == meta["oracle"], "file contents")
        r = b["answers"]["sat"]
        require(
            r["paired"]
            and not r["outside"]
            and r["changed"] != r["same"]
            and r["changed"] == (values[0] != values[1])
            and r["write_change"] == (scope == "write" and r["changed"]),
            "effect",
        )
        categories.update({q: int(value) for q, value in r.items()})
    result = {
        "pairs": len(index),
        "forms": 2,
        "answers_per_solver_per_form": len(index) * 7,
        "counts": categories,
    }
    print(result)
    (root / "pairs.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
