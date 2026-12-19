"""Check that adding a finite-initial probe did not change accepted CTL or witnesses."""

import argparse
import collections
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v58"))
from replay import read, write, require, sha, audit_trace


def main(a):
    root = a.grid / "ctl"
    old = read(V / "v61/ctl.json")
    latest = read(root / "summary.json")
    stats = collections.Counter()
    outcomes = collections.Counter()
    for name in (
        "distinct",
        "inputs",
        "membership",
        "groups",
        "answer_digest",
        "initial_confirmed",
        "total_confirmed",
        "inconsistent",
        "distribution",
    ):
        require(old[name] == latest[name], name)
    ledger = read(root / "ledger.json")
    labels = read(root / "membership.json")
    require(len(ledger) == 4352 and ledger.keys() == labels.keys(), "keys")
    for h, r in ledger.items():
        folder = root / h
        require(
            sha(folder / "answer.json") == r["data"]
            and sha(folder / "solver.log") == r["log"],
            "digest",
        )
        outcome = read(folder / "answer.json")
        require(
            outcome["initial_states_nonempty"] is True
            and outcome["ctl_initial_states_nonempty"] is True
            and outcome["status"].startswith("completed-"),
            "probes",
        )
        stats["models"] += 1
        stats["properties"] += len(outcome["properties"])
        if r["primary"] != "reach":
            continue
        d = a.grid / labels[h][0]
        require(sha(d / "model.smv") == h, "model")
        causal, count, assumptions = audit_trace(folder, read(d / "model.smv.map.json"))
        require(count == 1 and assumptions, "trace")
        stats["witnesses"] += 1
        outcomes[causal["terminal"]] += 1
    before = read(V / "v61/legacy.json")
    current = read(a.legacy / "legacy/summary.json")
    require(all(current[k] == before[k] for k in before if k != "binary"), "legacy")
    require(current["binary"] == latest["binary"], "binary")
    require(
        read(a.legacy / "compare/total.json") == read(V / "v35/comparison.json")
        and read(a.legacy / "compare/pairs.json") == read(V / "v35/pairs.json"),
        "pairs",
    )
    require(stats == dict(models=4352, properties=155392, witnesses=52), "volume")
    result = dict(
        binary=latest["binary"],
        solver=latest["solver"],
        answers=latest["answer_digest"],
        stats=stats,
        outcomes=outcomes,
        legacy=current["groups"],
    )
    if not a.audit:
        write(a.dest, result)
    require(read(a.dest) == result, "summary")
    print(stats, outcomes)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("grid", "legacy", "dest"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
