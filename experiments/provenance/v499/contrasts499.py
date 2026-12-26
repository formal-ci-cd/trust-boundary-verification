"""Partition the measured report outcomes by side-channel ordering and effective permissions."""

from collections import Counter

from side499 import GROUPS, NAMES, PILOT, D, answers, encode, ident
from trial499 import audit, load, require


def report():
    rows = {}
    for g in ("pilot", "rest"):
        doc = load(D / (g + ".json.gz"))
        tally = audit(g, doc)
        require(not tally["unknown"] and not tally["different"], "unfinished")
        rows.update(doc["rows"])

    def observed(p, t, s):
        row = rows[ident(p, t, s)]
        return dict(zip(sorted(answers("S", "u")), row["positive"], strict=True))

    counts = Counter()
    affected = []
    for p in GROUPS:
        a, b = [observed(p, "u", s) for s in "01"]
        counts["changed"] += a != b
        for n in NAMES:
            counts[n] += a[n] != b[n]
        for phase in ("saved", "sent"):
            n = f"no_delivery_object_3_{phase}_entry_exact_gain"
            counts[phase + "_lost"] += a[n] == "1" and b[n] == "0"
            counts[phase + "_added"] += a[n] == "0" and b[n] == "1"
        if a != b:
            affected.append(ident(p, "u", "0"))
    pilot = {}
    for t in "u01":
        for s in "01":
            x = observed(PILOT, t, s)
            pilot[t + s] = {
                n: x[n]
                for n in x
                if n in NAMES or "entry_exact_" in n or "same_initial" in n
            }
    return {
        "pairs": len(GROUPS),
        "counts": dict(counts),
        "different_pairs": affected,
        "pilot": pilot,
        "unique_models": len({x["model"] for x in rows.values()}),
    }


if __name__ == "__main__":
    rec = report()
    path = D / "contrasts.json"
    if not path.exists():
        with path.open("xb") as out:
            out.write(encode(rec))
    require(path.read_bytes() == encode(rec), "record")
    print(rec["counts"], rec["unique_models"])
