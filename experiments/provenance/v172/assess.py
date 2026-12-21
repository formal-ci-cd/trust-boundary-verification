"""Score both head-name classes and the single combined model independently."""

import sys
from collections import Counter
from pathlib import Path

from branch import dump, files, need, registry
from measure import evaluate, read, stages, verify
from trace165 import decode, witness

PIN = "89543c1eb85426a2029aa0fa4fe490342cad2f558dcd045ab1db9cf420312aa0"


def bind(m, r):
    flags = sorted(m["upload_presence"], key=lambda x: x["step"])
    need([(f["job"], f["step"]) for f in flags] == [(0, 1), (0, 4)], "sites")
    mode = r["params"][2]
    need(
        [f["assumed"] for f in flags] == [mode == "global", mode != "none"],
        "assumption",
    )
    spec = stages()
    spec.update(
        attempt="(" + flags[0]["attempted"] + " & " + flags[1]["attempted"] + ")",
        finish="(pc_j0 = done | pc_j0 = failed)",
    )
    for tag, op in [("topic", "="), ("other", "!=")]:
        for n in ["start", "attempt", "save", "finish", "p2"]:
            spec[tag + "_" + n] = f"(head_branch_r0 {op} v746f706963 & {spec[n]})"
    return spec


def traces(m, ans, blocks):
    hits = verify(m, ans, blocks)
    for b in ("topic", "other"):
        label = b + "_p2"
        if ans[label]:
            hits[label] = witness(blocks[label], m, label)
            s, _ = decode(blocks[label])
            need(
                all(
                    (x["head_branch_r0"] == "v746f706963") == (b == "topic") for x in s
                ),
                label,
            )
    return hits


def summarize(idx, res):
    unknown = {k: r["unknown"] for k, r in res.items() if "unknown" in r}
    mismatch = [
        k
        for k, r in res.items()
        if "answers" in r and r["answers"] != idx[k]["expected"]
    ]
    group = {}
    checks = Counter()
    for mask in sorted({k[:3] for k in idx}):
        for mode in ("none", "target", "global"):
            prefix = mask + "-" + mode + "-"
            trio = [res[prefix + n].get("answers") for n in ["free", "topic", "other"]]
            if not all(trio):
                continue
            free, x, y = trio
            for n in free:
                checks["partition"] += 1
                checks["unequal"] += free[n] != (x[n] or y[n])
            c = group.setdefault(mode, Counter())
            c["inputs"] += 1
            for n in ["finish", "attempt", "save", "p2"]:
                c[n] += free[n]
            baseline = res[mask + "-none-free"].get("answers")
            if not baseline:
                continue
            if baseline["p2"] and not free["p2"]:
                c["lost_p2"] += 1
                c["lost_p2_with_finish_and_attempt"] += (
                    free["finish"] and free["attempt"]
                )
            for b in ["topic", "other"]:
                c["lost_branch_finish"] += (
                    baseline[b + "_finish"] and not free[b + "_finish"]
                )
                c["lost_branch_p2"] += baseline[b + "_p2"] and not free[b + "_p2"]
    return {
        "pin": PIN,
        "groups": group,
        "unknown": unknown,
        "mismatch": mismatch,
        "checks": checks,
    }


if __name__ == "__main__":
    d = Path(sys.argv[1])
    a = "--audit" in sys.argv
    f = d / "plan.json"
    need(read(f.read_bytes()) == registry(), "inputs")
    idx, res = evaluate(
        f, d / "trial", Path(sys.argv[2]).resolve(), a, PIN, files, bind, traces
    )
    report = summarize(idx, res)
    print(report)
    out = d / "results.json"
    if not a:
        dump(out, report)
    need(read(out.read_bytes()) == report, "recount")
