"""Check saved admissions, path lengths and the known non-total model discrepancy."""

import json
import re
from collections import Counter
from pathlib import Path

from verify436 import STAGES

D = Path(__file__).resolve().parent
results = json.loads((D / "results.json").read_bytes())
rows = results["rows"]
old, new, solver = results["tools"]
assert [old, solver] == json.loads((D.parent / "v432/retest.json").read_bytes())["tools"]
assert [new, solver] == json.loads((D.parent / "v434/after1.json").read_bytes())["tools"]
assert len(rows) == 14
domain = {"empty": "empty-initial-domain", "dead": "non-total-model", "late_dead": "non-total-model"}
counts = Counter()
for case, row in rows.items():
    generated = case in ("read", "write")
    direct = dict(row["answers"])
    assert len(direct) == len(row["answers"])
    if generated:
        assert direct["AG !pr_artifact_boundary"] == (case == "write")
        assert not direct["AG !pr_object_restored"] and not direct["AG !pr_placement_context"]
    elif case not in domain:
        assert list(direct.values()) == [case == "constant_false"]
    if case not in domain:
        assert row["fsm"] == [True]
        assert sorted(k for k in direct if not direct[k]) == [x[0] for x in row["witnesses"]]
    for mode, pair in row["comparisons"].items():
        counts["comparisons"] += 1
        target = direct
        if mode.startswith("ag") and generated:
            target = {"AG !" + n[3:]: direct["AG !" + n[3:]] for n in STAGES}
        for field in ("status", "exit", "initial", "fsm", "published", "raw_witnesses"):
            assert pair["old"][field] == pair["new"][field], (case, mode, field)
        differs = case == "late_dead" and mode.startswith("ag")
        names = sorted(k for k in target if not target[k])
        for label, r in pair.items():
            key = (case, mode, label)
            assert r["same"] == (not differs) and r["n"] == len(target), key
            assert r["fsm"] == row["fsm"], key
            if differs:
                assert direct == {"AG !x": True}
                assert r["raw_witnesses"] == [["AG !x", 2, "TRUE"]], key
            if case in domain:
                assert r["status"] == domain[case] and r["exit"] != 0, key
                assert r["published"] == [], key
                continue
            assert r["initial"] == [True, True] and r["fsm"] == [True], key
            assert names == [w[0] for w in r["raw_witnesses"]], key
            assert r["exit"] == 0 and r["status"].startswith("completed-"), key
            assert r["published"] == [w[:2] for w in r["raw_witnesses"]], key
            assert all(w[1] > 0 for w in r["published"]), key
            if mode.startswith("ag") and names:
                assert r["ag_replayed"] is True, key
        if case in domain:
            counts["domain"] += 1
            counts["non_total_raw_difference"] += differs
        else:
            counts["regular"] += 1
            counts["answers"] += len(target)
            counts["false"] += len(names)
            counts["published"] += len(pair["new"]["published"])
            for expr, n, value in pair["new"]["raw_witnesses"]:
                if re.fullmatch(r"AG !\w+", expr):
                    assert value == "TRUE", (case, mode, expr)
                    counts["atomic"] += 1
                else:
                    counts["compound"] += 1
                counts["zero_step"] += n == 1
                counts["steps"] += n - 1
assert counts["comparisons"] == 43
print(dict(counts))
