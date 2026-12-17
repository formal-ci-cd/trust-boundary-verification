"""Additional induction queries for member receipts not reached by the scheduler."""

import argparse
from pathlib import Path

from checker16 import solve
from layout_terms import questions
from paired import get
from scan import digest, require, write


def main():
    p = argparse.ArgumentParser()
    p.add_argument("input", type=Path)
    p.add_argument("replay", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--timeout", type=int, default=90)
    p.add_argument("--bound", type=int, default=12)
    args = p.parse_args()
    args.method = "sat"
    results = []
    args.output.mkdir()
    for r in get(args.replay / "all.json"):
        if r["verdict"] == "reach":
            continue
        key, mode = r["key"], r["mode"]
        src = args.input / mode / key
        require(r["model"] == digest(src / "model.smv"), "pin")
        dest = args.output / (mode + "-" + key)
        dest.mkdir()
        m = get(src / "model.smv.map.json")
        _, flags = questions(m)
        sources = sorted(
            {t["object"] for t in m["member_receipts"] if t["received"] in flags}
        )
        # Prove the conjunction of absence of every relevant source AND every
        # matching receipt. If it fails, only the original goal can imply receipt.
        claims = {
            "initial": "TRUE",
            "either": "(" + " | ".join(sources + flags) + ")",
            "member": "(" + " | ".join(flags) + ")",
        }
        a = solve(args, key, src, dest, claims)["answers"]
        outcome = a["member"]
        if a["either"] == "unreachable":
            require(outcome != "reach", "contradiction")
            outcome = "unreachable"
        print(key, mode, a, outcome, flush=True)
        results.append(
            {"key": key, "mode": mode, "model": r["model"], "verdict": outcome}
        )
    write(args.output / "all.json", results)


if __name__ == "__main__":
    main()
