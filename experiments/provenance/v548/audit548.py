"""Post-evaluation differential checks. Do not interpret the new results as a second held-out sample."""

import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v541"))
from audit541 import audit, check, diff, inspect, load_units, pairs, rank, save


def constants(p):
    with p.open("rb") as f:
        check(
            next(f).startswith(b"-- Rust") and next(f).strip() == b"MODULE main", "SMV"
        )
        line = next(f)
        check(line.startswith(b"CONSTANTS ") and line.endswith(b";\n"), "declaration")
        literals = set(line[len(b"CONSTANTS ") : -2].split(b", "))
        rest = hashlib.file_digest(f, "sha256").hexdigest()
    return literals, rest


def verify_raw(w, previous):
    prereg = pairs.read(V / "v541/results.json")
    early = inspect(w, "updated", False)
    current = inspect(w, "final402", False)
    ext = inspect(w, "final100", True)
    check(
        current["compiler"] == ext["compiler"]
        and early["compiler"] == prereg["release"]
        and early["solver"] == current["solver"] == ext["solver"],
        "version",
    )
    a, b, c = early["trials"], current["trials"], ext["trials"]
    counts = Counter()
    for i, (x, y) in enumerate(zip(a, b, strict=True)):
        if x == y:
            continue
        check(
            x["status"] == "load_failed" and y["status"] == "flat", "unexpected change"
        )
        p, q = [w / name / f"{i:03d}" for name in ("updated", "final402")]
        log = (p / "load.log").read_text()
        [token] = re.findall('line [0-9]+: "(v[0-9a-f]+)" undefined', log)
        old, m = constants(p / "model.smv")
        new, n = constants(q / "model.smv")
        check(
            m == n
            and old.isdisjoint({token.encode()})
            and old | {token.encode()} == new,
            "domain or transition changed",
        )
        counts[bytes.fromhex(token[1:]).decode()] += 1
    check(c == inspect(w, "with6", True)["trials"], "development arm changed")
    follow = pairs.read(w / "extra/private.json")
    check(
        {int(i) for i in follow}
        == {i for i, r in enumerate(b) if i >= 100 and r.get("reason") == "missing"},
        "eligible reference set",
    )
    supplemented = b.copy()
    for number, item in follow.items():
        for h in item["additional"].values():
            check(pairs.sha(w / "extra" / h) == h, "dependency")
        result = item["result"]
        f = w / "extra" / f"{int(number):03d}-{len(item['additional']) - 1}"
        if result["status"] == "flat":
            check(
                result["model"] == pairs.sha(f / "model.smv")
                and b"NuSMV > OK153" in (f / "load.log").read_bytes(),
                "recovery",
            )
        supplemented[int(number)] = result
    roots = pairs.read(w / "roots-result.json")
    before, after = [pairs.read(p / "roots/results.json") for p in (previous, w)]
    check(before.keys() == after.keys() and len(after) == 1000, "generic inputs")
    root_changes = Counter()
    for k, values in before.items():
        check(values.keys() == after[k].keys(), "generic arms")
        for arm, x in values.items():
            y = after[k][arm]
            check(x["status"] == y["status"], "generic status")
            if y["status"] == "flat":
                check(
                    pairs.sha(w / "roots" / k / arm / "model.smv") == y["model"],
                    "generic model",
                )
                root_changes[
                    arm + ("/same" if y["model"] == x["model"] else "/different")
                ] += 1
    primary = load_units(w)
    known = {h for t in primary[:100] for h in t["inputs"]}
    index = [
        i
        for i, r in enumerate(primary)
        if i >= 100 and not known.intersection(r["inputs"])
    ]
    return {
        "compiler": current["compiler"],
        "solver": current["solver"],
        "constants": counts,
        "evaluation": diff(a[100:], b[100:]),
        "support_effect": diff(b[100:], supplemented[100:]),
        "no_shared_text": diff([a[i] for i in index], [b[i] for i in index]),
        "support_checksum": rank({n: row["additional"] for n, row in follow.items()}),
        "extra_files": sum(len(row["additional"]) for row in follow.values()),
        "generic": roots,
        "generic_delta": root_changes,
    }


def verify(doc):
    prior = pairs.read(V / "v541/results.json")
    audit(prior)
    check(doc["constants"] == {"none": 4, "completed": 1}, "activity")
    check(
        doc["evaluation"]["before"] == prior["evaluation"]["after"]
        and doc["support_effect"]["before"] == doc["evaluation"]["after"],
        "joins",
    )
    for key, flat, both, total in [
        ("evaluation", 274, 209, 302),
        ("support_effect", 278, 212, 302),
        ("no_shared_text", None, None, 299),
    ]:
        rec = doc[key]
        check(sum(rec["matrix"].values()) == rec["count"] == total, "size")
        for i, k in enumerate(["before", "after"]):
            counts = Counter()
            for transition, amount in rec["matrix"].items():
                counts[transition.split("/")[i]] += amount
            check(
                counts == rec[k]["groups"]
                and rec[k]["both"] == counts["both"]
                and rec[k]["flat"]
                == sum(counts[t] for t in ["save", "receive", "both", "neither"]),
                "cross-tab",
            )
        if flat:
            check((rec["after"]["flat"], rec["after"]["both"]) == (flat, both), key)
    check(
        doc["generic"]["flat"] == 971
        and doc["generic_delta"]
        == {"plain/same": 969, "plain/different": 2, "composite/same": 20},
        "roots",
    )
    print(
        "5 previously undefined constants, 274/302 flattened after correction; 278/302 with additional definitions."
    )


if __name__ == "__main__":
    p = D / "results.json"
    if len(sys.argv) > 1:
        doc = verify_raw(Path(sys.argv[1]), Path(sys.argv[2]))
        verify(doc)
        if sys.argv[3:] == ["--record"]:
            save(p, doc)
        else:
            check(pairs.read(p) == doc, "archive")
    else:
        verify(pairs.read(p))
