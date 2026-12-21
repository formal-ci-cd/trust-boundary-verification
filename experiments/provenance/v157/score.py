"""Recount declaration-order and exhaustive answers, retaining unit-level counterexamples."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from orders import digest, dump, freeze, need

PIN = "2885644e03106d9a14a741176f5579bd6c080d047ea13472f9b7210149a57344"


def score(d):
    pin = d / "expected.json"
    plan = freeze()
    rows = json.loads((d / "rows.json").read_bytes())
    need(
        digest(pin.read_bytes()) == PIN
        and json.loads(pin.read_bytes()) == plan
        and plan.keys() == rows.keys(),
        "inputs",
    )
    reports = {k: Counter() for k in ["free", "ab", "ba"]}
    fixed_misses = []
    for key, row in rows.items():
        subject = plan[key]
        work = d / "models" / key
        for name, h in subject["files"].items():
            need(digest((work / name).read_bytes()) == h, "input version")
        for f, token in [
            ("pair.smv", "model"),
            ("audit.smv", "audit"),
            ("ctl.out", "log"),
        ]:
            need(digest((work / f).read_bytes()) == row[token], "evidence")
        text = (work / "ctl.out").read_text()
        need(
            "No deadlock state exists" in text
            and re.search(r"-- specification FALSE\s+is false", text),
            "initial state",
        )
        answer = row["answers"]
        need(
            set(answer)
            == {
                "a",
                "b",
                "p2",
                "write",
                "both",
                "credit",
                "early",
                "wrong_a",
                "wrong_b",
            },
            "property set",
        )
        for n, v in answer.items():
            [value] = re.findall(
                r"^-- specification AG !audit_" + n + r"\s+is (true|false)\s*$",
                text,
                re.MULTILINE,
            )
            need(v is (value == "false"), "answer")
        for n in ["both", "credit", "early", "wrong_a", "wrong_b"]:
            need(not answer[n], n)
        group = reports[subject["v"][0]]
        group["n"] += 1
        for n, v in subject["expected"].items():
            group[n] += v
            group[n + "_mismatch"] += v != answer[n]
            group[n + "_fixed_mismatch"] += v != subject["fixed"][n]
        if subject["expected"]["p2"] != subject["fixed"]["p2"]:
            fixed_misses.append(key)
        group["each_separately"] += answer["a"] and answer["b"]
    return {
        "plan": PIN,
        "groups": reports,
        "fixed_misses": sorted(fixed_misses),
        "invariants_checked": 5 * len(rows),
    }


if __name__ == "__main__":
    res = score(Path(sys.argv[1]))
    if len(sys.argv) == 3:
        dump(Path(sys.argv[2]), res)
    else:
        need(
            res == json.loads((Path(__file__).parent / "results.json").read_text()),
            "published",
        )
    print(res)
