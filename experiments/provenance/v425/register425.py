"""Before any new measurement, select exactly one representative per prior SMV byte string."""

import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v409"))
from check409 import graph_table, membership, need, originals, read, template


def expected(labels, bits):
    prev = dict(zip(labels, map(int, bits), strict=True))
    vals = []
    for phase in ("saved", "sent"):
        prefix = "no_boundary_outcome_" + phase
        gain = prev[prefix + "_yes"]
        plain = prev[prefix + "_no"]
        branch = prev[prefix + "_entry_branch"]
        need(
            (gain, plain) == (prev["to_failure"], prev["to_success"]),
            "mandatory receipt after publish",
        )
        # Both alternatives are controlled by scheduling, with settings fixed in this family.
        vals.extend(
            [
                prev[prefix],
                gain,
                plain,
                0,
                branch,
                0,
                0,
                0,
                prev[prefix + "_entry_stuck"],
                gain * plain,
            ]
        )
    return "".join(map(str, vals))


def generate():
    base = originals()
    labels, _, allkeys, known = membership("full")
    extra = graph_table(labels)
    reps = {}
    strata = Counter()
    picked = bytearray((len(allkeys) + 7) // 8)
    for i, (key, flag, _) in enumerate(allkeys):
        bits, raw, *_ = (
            base["ancestors" if flag else "direct"][key] if key in known else extra[key]
        )
        if raw in reps:
            need(reps[raw][2] == bits, "old mismatch")
            continue
        vals = expected(labels, bits)
        reps[raw] = (i, vals, bits)
        picked[i // 8] |= 1 << (i % 8)
        strata[(key[-5:], flag)] += 1
    need(len(reps) == 81750 and len(allkeys) == 110814, "scope")
    ranks = {}
    for raw, (i, vals, _) in reps.items():
        key, flag, _ = allkeys[i]
        tag = (key[-5:], flag, vals)
        ranks.setdefault(tag, []).append((raw, i))
    sample = sorted(i for group in ranks.values() for _, i in sorted(group)[:2])
    partition = {"pilot": set(sample)}
    record = {
        "accepted": picked.hex(),
        "pilot": sample,
        "scope": len(allkeys),
        "models": len(reps),
        "strata": {k + "-" + str(int(f)): n for (k, f), n in strata.items()},
        "phases": {},
    }
    for phase in ["pilot", "rest"]:
        selected = [
            (i, raw, vals)
            for raw, (i, vals, _) in reps.items()
            if (i in partition["pilot"]) == (phase == "pilot")
        ]
        h = sha256()
        for item in selected:
            h.update(template.encode(item))
        record["phases"][phase] = {
            "rows": len(selected),
            "sha": h.hexdigest(),
            "counts": dict(Counter(v for _, _, v in selected)),
        }
    return record


if __name__ == "__main__":
    doc = generate()
    p = D / "registered.json"
    if "--write" in sys.argv:
        with p.open("x") as f:
            print(json.dumps(doc, sort_keys=True, indent=2), file=f)
    need(read(p.read_bytes()) == doc, "record")
    print(doc["phases"])
