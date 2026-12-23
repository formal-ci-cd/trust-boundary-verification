"""Recount public CLI checks without rerunning NuSMV."""

import json
import sys
from collections import Counter
from pathlib import Path

from paired233 import DECISIONS, FIELDS, MODES, V, need, read, unpack

P = Path(__file__).parent


def summarize(tests):
    old = unpack(V / "v230")
    need(old.keys() == tests.keys(), "membership")
    total = Counter()
    for k, (_, refs) in old.items():
        runs = tests[k]
        need(runs.keys() == MODES.keys() and len(runs) == 4, "mode")
        total["inputs"] += 1
        for tag, test in runs.items():
            need(
                len(test["archive"]) == 64
                and all(c in "0123456789abcdef" for c in test["archive"]),
                "archive",
            )
            need(set(test["ms"]) == {"compile", "full", *DECISIONS}, "commands")
            total["attempts"] += 1
            if "unknown" in test:
                total["unknown"] += 1
                continue
            a = test["answers"]
            need(
                a.keys() == FIELDS.keys() and all(type(v) is bool for v in a.values()),
                "columns",
            )
            errors = sorted(t for t, v in a.items() if v != refs[tag][t])
            need(test["disagreements"] == errors, k)
            total["full_answers"] += len(a)
            total["focused_answers"] += len(DECISIONS)
            total["different"] += len(errors)
    return total


def pack(data):
    rows = data["rows"]
    totals = summarize(rows)
    out = P / "agreement.jsonl"
    with out.open("x") as stream:
        print(
            json.dumps(
                {
                    "meta": data["meta"],
                    "counts": totals,
                    "columns": list(FIELDS),
                    "order": list(MODES),
                },
                sort_keys=True,
            ),
            file=stream,
        )
        for k, r in sorted(rows.items()):
            marks = []
            for tag in MODES:
                case = r[tag]
                if "unknown" in case:
                    marks.append({"unknown": case["unknown"]})
                else:
                    marks.append("".join(str(int(case["answers"][t])) for t in FIELDS))
            print(
                json.dumps(
                    [k, marks, [r[t]["archive"] for t in MODES]], separators=(",", ":")
                ),
                file=stream,
            )


def recount():
    first, *lines = (P / "agreement.jsonl").read_bytes().splitlines()
    meta = read(first)
    need(meta["columns"] == list(FIELDS) and meta["order"] == list(MODES), "header")
    base = unpack(V / "v230")
    totals = Counter()
    used = set()
    for line in lines:
        k, entries, archives = read(line)
        need(k in base and k not in used, "inventory")
        used.add(k)
        totals["inputs"] += 1
        for tag, mark, h in zip(MODES, entries, archives, strict=True):
            need(len(h) == 64, "sha")
            totals["attempts"] += 1
            if isinstance(mark, dict):
                need(set(mark) == {"unknown"}, "unknown")
                totals["unknown"] += 1
                continue
            need(set(mark) <= set("01"), "answer type")
            expected = base[k][1][tag]
            totals["full_answers"] += len(mark)
            totals["focused_answers"] += len(DECISIONS)
            totals["different"] += sum(
                (c == "1") != expected[n] for c, n in zip(mark, FIELDS, strict=True)
            )
    need(used == base.keys() and totals == meta["counts"], "counts")
    return dict(totals)


if __name__ == "__main__":
    if "--record" in sys.argv:
        pack(read(Path(sys.argv[1]).read_bytes()))
    print(recount())
