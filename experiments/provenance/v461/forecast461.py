"""Translate historical 48-question answers, preserving the v425 representative indices."""

import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v409"))
from check409 import graph_table, membership, need, originals, read, template

FIXED = "4e1a277ea5ed3ace5f21bff3111571b86748a9ce428bc16c24f411810aab1549"


def plan():
    raw = (V / "v425/registered.json").read_bytes()
    need(sha256(raw).hexdigest() == FIXED, "v425 registration")
    return read(raw)


def exact(labels, bits):
    values = dict(zip(labels, bits, strict=True))
    result = ""
    for phase in ("saved", "sent"):
        prefix = f"no_boundary_outcome_{phase}_entry_"
        result += "".join(values[prefix + n] for n in ("stuck", "only_yes", "only_no", "branch"))
        # In this family a saved report must be restored on every terminating execution.
        result += "0000"
    return result


def rows():
    prior = plan()
    accepted = bytes.fromhex(prior["accepted"])
    labels, _, allkeys, known = membership("full")
    base = originals()
    extra = graph_table(labels)
    seen, predicted = {}, {}
    need(len(allkeys) == prior["scope"] == 110814, "prior keys")
    for i, (k, ancestors, _) in enumerate(allkeys):
        source = base["ancestors" if ancestors else "direct"] if k in known else extra
        old, model = source[k][:2]
        chosen = bool(accepted[i // 8] & (1 << (i % 8)))
        need(chosen == (model not in seen), ("representative", i))
        if not chosen:
            need(seen[model] == old, ("duplicate", i))
            continue
        seen[model] = old
        if old not in predicted:
            predicted[old] = exact(labels, old)
        yield i, model, old, predicted[old]
    need(len(seen) == prior["models"] == 81750, "coverage")


def generate():
    return {i: (model, bits) for i, model, _, bits in rows()}


def register(data):
    pilot = set(plan()["pilot"])
    need(len(pilot) == 76 and pilot <= data.keys(), "pilot")
    out = {}
    for stage in ("pilot", "rest", "all"):
        stamp = sha256()
        counts = Counter()
        for i in sorted(data):
            if stage != "all" and (i in pilot) != (stage == "pilot"):
                continue
            model, bits = data[i]
            stamp.update(template.encode([i, model, bits]))
            counts[bits] += 1
        out[stage] = {"rows": sum(counts.values()), "sha": stamp.hexdigest(),
                      "counts": dict(counts)}
    return out


if __name__ == "__main__":
    import json
    print(json.dumps(register(generate()), indent=2, sort_keys=True))
