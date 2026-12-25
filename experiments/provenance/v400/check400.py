"""Cross-reference the four demonstration models with the recorded comparisons."""

import gzip
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v399"))
from joint399 import SEED, inputs, need, read, selected


def check():
    root = D.parents[2] / "examples/receipt-dependencies"
    names = ("free", "wait-first", "one", "two")
    keys = ("0000004-d-DDDDD", "0000014-d-DDDDD", *SEED)
    rows = read((D / "results.json").read_bytes())
    a = read(gzip.decompress((D.parent / "v391/graphs.json.gz").read_bytes()))["rows"]
    b = {}
    for label in ("pilot", "rest"):
        b.update(read((D.parent / "v399" / (label + ".json")).read_bytes())["rows"])
    need(set(rows) == set(names), "examples")
    for i, (k, n) in enumerate(zip(keys, names, strict=True)):
        for file, data in inputs(k).items():
            path = root / (n + ".yml" if file == "source.yml" else file)
            need(path.read_bytes() == data, k)
        old = (a if i < 2 else b)[k]
        need(rows[n]["model"] == old["model"], n)
        obs = old["answers"]
        missed = bool(obs["j2_failed"] or obs["j2_skipped"])
        joint = bool(obs["joint399_2"]) if i >= 2 else False
        if i < 2:
            need(not missed, "non-success")
        expected = [
            bool(obs["no_pr_artifact_boundary"]),
            bool(obs["no_boundary_outcome_saved_entry_branch"]),
            bool(obs["j4_done"]),
            missed,
            joint,
        ]
        need(
            rows[n]["answers"] == expected and all(type(x) is bool for x in expected), n
        )
    totals = Counter()
    for x, y, i, left, right in selected():
        a1, a2 = b[x]["answers"], b[y]["answers"]
        delta = {q for q in a1 if a1[q] != a2[q]}
        need(all(q.startswith("joint399_") for q in delta), "old questions")
        name = f"joint399_{i}"
        need(a1[name] == left and a2[name] == right, "extra question")
        totals[x[-5:], left, right, len(delta)] += 1
    need(
        totals
        == {
            ("AAAAA", True, True, 0): 37,
            ("AAAAA", False, False, 0): 2,
            ("DDDDD", True, False, 1): 35,
            ("DDDDD", True, False, 2): 4,
        },
        "counts",
    )
    print("4 model identities and 78 paired comparisons checked")


if __name__ == "__main__":
    check()
