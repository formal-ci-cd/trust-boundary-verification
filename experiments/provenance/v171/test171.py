import sys
from collections import Counter
from pathlib import Path

from design import document, dump, need, plan
from measure import evaluate, read, stages, verify

PIN = "7641a830c0a4390f045ac270cd757ed5bac436949e7e6458e0497e7fdc8cb307"


def bind(m, r):
    flags = sorted(m["upload_presence"], key=lambda x: x["step"])
    need([(x["job"], x["step"]) for x in flags] == [(0, 1), (0, 3)], "upload positions")
    mode = r["params"][-1]
    need(
        [x["assumed"] for x in flags] == [mode == "global", mode != "none"],
        "assumptions",
    )
    spec = stages()
    spec.update(
        first=flags[0]["attempted"],
        target=flags[1]["attempted"],
        finish="(pc_j0 = done | pc_j0 = failed)",
    )
    return spec


def main(root, b, audit):
    p = root / "plan.json"
    need(read(p.read_bytes()) == plan(), "frozen")
    rows, results = evaluate(p, root / "runs", b, audit, PIN, document, bind, verify)
    report = {"groups": {}, "unknown": {}, "mismatch": [], "pin": PIN}
    for k, r in rows.items():
        mode = r["params"][-1]
        cnt = report["groups"].setdefault(mode, Counter())
        cnt["n"] += 1
        row = results[k]
        if "unknown" in row:
            report["unknown"][k] = row["unknown"]
            continue
        a = row["answers"]
        if a != r["expected"]:
            report["mismatch"].append(k)
        for label, yes in a.items():
            cnt[label] += yes
        base = results[k.split("-")[0] + "-none"]
        if "answers" in base:
            ref = base["answers"]
            cnt["finish_removed"] += ref["finish"] and not a["finish"]
            cnt["p2_removed"] += ref["p2"] and not a["p2"]
            cnt["p2_added"] += a["p2"] and not ref["p2"]
        cnt["blocked_after_first"] += a["first"] and not a["finish"]
    out = root / "results.json"
    if not audit:
        dump(out, report)
    need(read(out.read_bytes()) == report, "recount")
    print(report)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
