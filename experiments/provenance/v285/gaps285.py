"""Count known translation gaps by layer and evidence in the emitted map."""

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v72"))
from audit import check, digest, keys, layer, read, scores, target, write
from compare import best


def missing_positions(store, base):
    for name, want in read(V / "v71/lock.json")["entries"].items():
        check(digest(store / name) == want, name)
    results = read(base / "results.json")
    cases = read(store / "resolved.json")
    check(cases.keys() == results.keys() and len(cases) == 1000, "cases")
    counts = Counter()
    reasons = Counter()
    groups = Counter()
    diagnostics = Counter()
    versions = Counter()
    calls = Counter()
    roots = defaultdict(set)
    for key, g in cases.items():
        arm = best(results[key])
        run = results[key][arm]
        ops = [
            e
            for e in g["edges"]
            if target(e) and "artifact" in e["ref"].lower().split("@")[0]
        ]
        if run["status"] != "flat" or not ops:
            continue
        d = base / key / arm
        p = d / "model.smv.map.json"
        check(digest(p) == run["mapping"], "map")
        record = read(p)
        ir = record["ir"]
        grades = scores(g, ops, d, True)

        def normalize(s, dirname=d):
            return re.sub(
                r"（caller [^）]*）(?=\.steps\[)",
                "",
                s.removeprefix("./").removeprefix(str(dirname) + "/"),
            )

        by = defaultdict(list)
        for j in ir["jobs"]:
            for t in j["steps"]:
                by[normalize(t["source"])].append({o["kind"] for o in t["operations"]})
        codes = defaultdict(set)
        for r in ir["diagnostics"]:
            codes[normalize(r["source"])].add(r["code"])
        for e, grade in zip(ops, grades, strict=True):
            if grade == "all":
                continue
            check(grade == "missing", "grade")
            kind = {
                "actions/upload-artifact": "Upload",
                "actions/upload-artifact/merge": "MergeArtifacts",
                "actions/download-artifact": "Download",
            }[e["ref"].lower().split("@")[0]]
            layer_id = layer(g, e)
            addresses = set(keys(g, e))
            defs = [s for a in addresses for s in by[a]]
            local = sorted({c for a in addresses for c in codes[a]})
            if not defs:
                reason = "no_step"
                alt = results[key].get("composite")
                calls["not_supplied" if alt is None else alt["status"]] += 1
            elif all(kind not in s for s in defs):
                reason = "no_operation"
            elif all(kind in s for s in defs):
                reason = "no_object"
            else:
                reason = "mixed"
            counts[layer_id] += 1
            if "action-contract" in local:
                ref = e["ref"].lower().split("@", 1)[1]
                tag = (
                    ref
                    if re.fullmatch(r"v[123]", ref)
                    else "revision"
                    if re.fullmatch(r"[0-9a-f]{40}", ref)
                    else "other"
                )
                versions[kind + "/" + tag] += 1
            reasons[layer_id + "/" + kind + "/" + reason] += 1
            roots[reason].add(key)
            if defs:
                groups[
                    layer_id
                    + "/"
                    + kind
                    + "/"
                    + ("+".join(sorted(set().union(*defs))) or "empty")
                ] += 1
                diagnostics[
                    layer_id + "/" + kind + "/" + ("+".join(local) or "none")
                ] += 1
    return {
        "layers": counts,
        "versions": versions,
        "no_step_alternative": calls,
        "reasons": reasons,
        "inputs_per_reason": {k: len(v) for k, v in roots.items()},
        "observed": groups,
        "diagnostics": diagnostics,
    }


def report(store, base):
    out = missing_positions(store, base)
    check(out["layers"] == {"root": 45, "workflow": 1, "action": 31}, "prior")
    return out


if __name__ == "__main__":
    out = report(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
    p = Path(sys.argv[3])
    if "--audit" not in sys.argv:
        write(p, out)
    check(read(p) == out, "results")
    print(out)
