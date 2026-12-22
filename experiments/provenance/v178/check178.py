"""Sensitivity to an unobserved choice of three small external programs."""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v171"))
from cases178 import document, registry
from measure import dump, evaluate, need, read, stages, verify

PIN = "9b28f2ffdcf83cfa6c1e4de6813ed21857ab71be09a4e1ef055db90fc87f9769"


def bind(m, r):
    [u] = m["upload_presence"]
    need(u["assumed"] == r["params"][-1] and u["step"] == 3, "upload")
    spec = stages()
    spec.update(
        finished="(pc_j0 = done | pc_j0 = failed)",
        attempted=u["attempted"],
        empty=u["empty"],
    )
    return spec


def summarize(items, rows):
    report = {
        "pin": PIN,
        "unanswered": {},
        "mismatches": {},
        "groups": {},
        "mixed_cases": [],
    }
    for k, v in items.items():
        _build, _sibling, folder, _up, _down, _write, assume = v["params"]
        mode = "target" if assume else "none"
        group = report["groups"].setdefault(mode, Counter())
        group["n"] += 1
        if "unknown" in rows[k]:
            report["unanswered"][k] = rows[k]["unknown"]
            continue
        answers = rows[k]["answers"]
        need(answers["start"], "context")
        expected = v["expected"]
        group["finished"] += answers["finished"]
        if expected is None:
            group["no_valid_reference"] += 1
            group["unscored_finish"] += answers["finished"]
            group["unscored_p2"] += answers["p2"]
            continue
        for name in expected:
            group["expected_" + name] += expected[name]
            group[name] += answers[name]
            if expected[name] != answers[name]:
                report["mismatches"].setdefault(k, []).append(name)
        values = {
            x["p2"] for x in v["reference"].values() if not assume or x["consistent"]
        }
        if len(values) == 2:
            if not assume:
                report["mixed_cases"].append(k)
            group["mixed"] += 1
            group["mixed_folder" if folder else "mixed_literal"] += 1
            group["mixed_detected"] += answers["p2"]
        elif True in values:
            group["always"] += 1
        else:
            group["never"] += 1
        for case, label in v["reference"].items():
            if assume and not label["consistent"]:
                continue
            group[case + "_sampled"] += 1
            group[case + "_excess"] += answers["p2"] and not label["p2"]
            group[case + "_missed"] += not answers["p2"] and label["p2"]
    return report


if __name__ == "__main__":
    base = Path(sys.argv[1])
    audit = "--audit" in sys.argv
    p = base / "plan.json"
    need(registry() == read(p.read_bytes()), "oracle")
    items, rows = evaluate(
        p,
        base / "runs",
        Path(sys.argv[2]).resolve(),
        audit,
        PIN,
        document,
        bind,
        verify,
    )
    result = summarize(items, rows)
    path = base / "results.json"
    if not audit:
        dump(path, result)
    need(read(path.read_bytes()) == result, "recount")
    print(result)
