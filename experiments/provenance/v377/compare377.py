"""Join frozen closure predictions to five derived fields of the independent v376 oracle."""

import json
import sys
from collections import Counter
from hashlib import sha256

from conditional377 import HERE, RULES, need, predictions, record

sys.path.insert(0, str(HERE.parent / "v376"))
from reference376 import expected

PIN = "e8b1bb385881fd3a39bf0d599c6ec0ca6a1d6b43ba57447a8c4e8d2343783ac6"


def independent(key):
    q = expected(key)
    need(len(q) == 48 and all(type(value) is bool for value in q.values()), key)
    mask = sum(
        val
        for val, name in ((1, "only_no"), (2, "only_yes"), (4, "branch"))
        if q["no_boundary_outcome_saved_entry_" + name]
    )
    failed = any(q[f"j{i}_failed"] for i in range(5))
    return (
        mask,
        int(failed),
        int(q["terminal_without_receipt"]),
        int(q["to_success"]),
        int(q["to_failure"]),
    )


def compare():
    plan = json.loads((HERE / "results.json").read_bytes())
    stamp = sha256()
    frozen = {}
    for k, v in predictions():
        need(k not in frozen, k)
        frozen[k] = v
        stamp.update(record(k, v))
    need(
        len(frozen) == 53760 and stamp.hexdigest() == plan["sha256"] == PIN,
        "registered predictions",
    )
    reference = sha256()
    fields = plan["columns"][1:]
    totals = Counter()
    count = Counter()
    examples = {}
    for k, v in frozen.items():
        target = independent(k)
        reference.update(record(k, target))
        if v != target:
            rule = k.split("-")[-1]
            count[rule] += 1
            examples.setdefault(rule, [k, v, target])
            totals.update(
                n for n, x, y in zip(fields, v, target, strict=True) if x != y
            )
    return {
        "registered": PIN,
        "oracle": reference.hexdigest(),
        "rows": len(frozen),
        "columns": fields,
        "rows_different": sum(count.values()),
        "differences_by_rule": {r: count[r] for r in RULES},
        "differences_by_field": {f: totals[f] for f in fields},
        "first": examples,
    }


if __name__ == "__main__":
    print(json.dumps(compare(), indent=2, sort_keys=True))
