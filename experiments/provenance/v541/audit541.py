"""Anonymous published pairwise cross-tabs. Local mode verifies hashes, flags and roles."""

import sys
from collections import Counter
from pathlib import Path

from measure541 import D, check, load_units, pairs, reason, roles, save
from structural538 import rank


def inspect(w, label, extended):
    folder = w / label
    units = load_units(w)
    meta = pairs.read(folder / "private.json")
    trials = meta["trials"]
    check(len(trials) == (100 if extended else 402), "length")
    files = pairs.read(w / "v2/index.json") if extended else {}
    for i, r in enumerate(trials):
        p = folder / f"{i:03d}"
        unit = units[i]
        for key, h in {**unit["support"], **files.get(str(i), {})}.items():
            check(pairs.sha(p / Path(key).name) == h, "input SHA")
        if r["status"] == "rejected":
            check(
                reason(p) == r["reason"] and not (p / "model.smv").exists(), "rejection"
            )
            continue
        check(r["status"] in ("flat", "timeout", "load_failed"), "unhandled")
        m = pairs.read(p / "model.smv.map.json")
        check({j["run"] for j in m["ir"]["jobs"]} == {0, 1}, "two runs")
        check(all(v == r[k] for k, v in roles(m).items()), "roles")
        if r["status"] == "flat":
            check(pairs.sha(p / "model.smv") == r["model"] and r["runs"] == 2, "SMV")
            log = (p / "load.log").read_bytes()
            check(
                b"NuSMV > OK153" in log
                and b"Number of bits:" in log
                and not any(
                    t in log.upper() for t in (b"ERROR", b"ABORTING", b"UNDEFINED")
                ),
                "hierarchy",
            )
    return meta


def label(r):
    if r["status"] != "flat":
        return r.get("reason", r["status"])
    return ("neither", "receive", "save", "both")[
        int(r["sender"]) * 2 + int(r["receiver"])
    ]


def result(row):
    counts = Counter(label(r) for r in row)
    flat = [r for r in row if r["status"] == "flat"]
    both = [r for r in flat if r["sender"] and r["receiver"]]
    return {
        "groups": dict(counts),
        "flat": len(flat),
        "generated": sum(r["status"] != "rejected" for r in row),
        "both": len(both),
        "both_with_region": sum(
            "artifact-region-unexpressed" in r["diagnostics"] for r in both
        ),
        "both_with_unsupported_role": sum(r["partial"] for r in both),
    }


def diff(a, b):
    transitions = Counter(label(x) + "/" + label(y) for x, y in zip(a, b, strict=True))
    return {
        "before": result(a),
        "after": result(b),
        "matrix": dict(transitions),
        "count": len(a),
        "both_gain": sum(
            v
            for k, v in transitions.items()
            if k.endswith("/both") and k != "both/both"
        ),
        "both_loss": sum(
            v
            for k, v in transitions.items()
            if k.startswith("both/") and k != "both/both"
        ),
        "same_smv": sum(
            x["status"] == y["status"] == "flat" and x["model"] == y["model"]
            for x, y in zip(a, b, strict=True)
        ),
    }


def record(w, before, after, s0, s1):
    docs = [inspect(w, l, i >= 2) for i, l in enumerate((before, after, s0, s1))]
    orig = pairs.read(D.parent / "v538/summary.json")
    check(
        docs[0]["compiler"] == docs[2]["compiler"] == orig["compiler"]
        and docs[1]["compiler"] == docs[3]["compiler"]
        and len({r["solver"] for r in docs}) == 1,
        "executables",
    )
    a, b, c, d = [r["trials"] for r in docs]
    earlier = load_units(w)[:100]
    overlap = {h for q in earlier for h in q["inputs"]}
    novel = [
        i
        for i, q in enumerate(load_units(w))
        if i >= 100 and not overlap.intersection(q["inputs"])
    ]
    return {
        "baseline": docs[0]["compiler"],
        "release": docs[1]["compiler"],
        "solver": docs[0]["solver"],
        "support_digest": rank(pairs.read(w / "v2/index.json")),
        "development": diff(a[:100], b[:100]),
        "evaluation": diff(a[100:], b[100:]),
        "overlap_pairs": len(b) - 100 - len(novel),
        "disjoint_texts": diff([a[i] for i in novel], [b[i] for i in novel]),
        "supplemented": diff(c, d),
        "support_effect": diff(b[:100], d),
    }


def audit(doc):
    lock = pairs.read(D / "lock.json")
    check(
        lock["development"]["pairs"] == 100
        and lock["evaluation"]["pairs"] == 302
        and lock["overlap_texts"] == 2,
        "lock",
    )
    check(
        doc["overlap_pairs"] == 302 - doc["disjoint_texts"]["count"],
        "overlap occurrences",
    )
    for group in [
        "development",
        "evaluation",
        "supplemented",
        "support_effect",
        "disjoint_texts",
    ]:
        x = doc[group]
        n = x["count"]
        check(
            n == 299
            if group == "disjoint_texts"
            else n == (302 if group == "evaluation" else 100),
            "population",
        )
        m = x["matrix"]
        check(
            sum(m.values()) == n and all(type(k) is int and k > 0 for k in m.values()),
            "grid",
        )
        for j, title in enumerate(["before", "after"]):
            t = x[title]
            codes = Counter()
            for k, v in m.items():
                codes[k.split("/")[j]] += v
            check(
                codes == t["groups"]
                and t["both"] == codes["both"]
                and t["flat"]
                == sum(codes[k] for k in ("both", "save", "receive", "neither")),
                "role totals",
            )
            check(
                t["generated"] == t["flat"] + codes["load_failed"] + codes["timeout"]
                and 0 <= t["both_with_region"] <= t["both"]
                and 0 <= t["both_with_unsupported_role"] <= t["both"],
                "flat",
            )
        check(
            x["both_gain"] == x["after"]["both"] - m.get("both/both", 0)
            and x["both_loss"] == x["before"]["both"] - m.get("both/both", 0),
            "changes",
        )
        print(
            group,
            [(x[k]["flat"], x[k]["both"]) for k in ("before", "after")],
            x["both_gain"],
            x["both_loss"],
        )
    check(
        doc["development"]["before"]["both"] == 65
        and doc["development"]["before"]["flat"] == 88,
        "reference",
    )
    check(
        doc["support_effect"]["before"] == doc["development"]["after"]
        and doc["support_effect"]["after"] == doc["supplemented"]["after"],
        "joins",
    )


if __name__ == "__main__":
    path = D / "results.json"
    if len(sys.argv) > 1:
        doc = record(Path(sys.argv[1]), *sys.argv[2:6])
        audit(doc)
        if sys.argv[6:] == ["--record"]:
            save(path, doc)
        else:
            check(doc == pairs.read(path), "published stats")
    else:
        audit(pairs.read(path))
