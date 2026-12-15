"""Audit transfer observations without turning a missing channel into a negative answer."""

import sys
from collections import Counter
from pathlib import Path

from cohort_v3 import digest, load
from consistency_audit import logs, validate
from edge import sha
from levels import save
from receipt import COMMAND, decode
from scope import stats


def check(root, kind):
    config = {
        "named": (
            "receipt3",
            "n",
            "receipt-traces.tgz",
            "f04f57bd8f4fead01338707bb6cb58565de657f5ad7b40187ad47b935b0f34ff",
        ),
        "whole": (
            "whole",
            "sites",
            "whole-traces.tgz",
            "7f647755c6e8b6d26f3803253eaaed1c467797d0a04adfc5ffa0a56f99fec2e8",
        ),
    }
    folder, n, log, pin = config[kind]
    d = root / folder
    validate(digest(d / "SHA256SUMS") == pin, "archive input drift")
    validate((d / "commands").read_bytes() == COMMAND, "question drift")
    for line in (d / "SHA256SUMS").read_text().splitlines():
        h, name = line.split()
        validate(digest(d / name) == h, "changed file")
    records = load(d / "records.json")
    ids = [r["id"] for r in records]
    validate(
        len(ids) == 107
        and len(set(ids)) == 107
        and ids == [r["id"] for r in load(root / "invariants/records.json")],
        "cohort drift",
    )
    selected = [r for r in records if r[n]]
    table = logs(root / log, selected)
    validate(
        [r["id"] for r in selected] == sorted(map(int, (d / "order").read_text().split())),
        "selection drift",
    )
    observations = []
    for r in selected:
        idx = str(r["id"])
        validate(digest(d / (idx + ".smv")) == r["model"], "unverified model")
        timing, hashline = table[idx + "/status"].decode().splitlines()
        code, seconds = map(int, timing.split())
        body = table[idx + "/solver.log"]
        validate(sha(body) == hashline.split()[0], "log drift")
        answer = decode(body, code)
        observations.append(dict(id=r["id"], code=code, seconds=seconds, log=sha(body), **answer))
    result = dict(
        count=len(selected),
        unexpressed=107 - len(selected),
        archive=digest(root / log),
        sites=sum(r[n] for r in selected),
        sources=sum(r["origins"] for r in selected),
        invariant=dict(Counter(r["invariant"] for r in observations)),
        exit={str(k): v for k, v in Counter(r["code"] for r in observations).items()},
        joint=dict(Counter(r["invariant"] + "/" + r["existence"] for r in observations)),
    )
    if kind == "named":
        result["projection"] = dict(Counter(r["baseline"] for r in records))
        for label, expected in [
            ("normal", ("proved", "present")),
            ("skip", ("proved", "absent")),
            ("initial", ("counterexample", "present")),
            ("other", ("counterexample", "present")),
        ]:
            actual = decode((d / label / "solver.log").read_bytes(), 0)
            validate(
                (actual["invariant"], actual["existence"]) == expected, "wrong synthetic witness"
            )
    else:
        result["sites_per_medium"] = dict(sum((Counter(r["kinds"]) for r in selected), Counter()))
        result["largest_input_sites"] = max(x[n] for x in selected)
    return result, observations


def audit(root):
    coverage = load(root / "scope2/summary.json")
    trials = load(root / "scope2/observations.json")
    for col in ["single", "repeated"]:
        validate(stats(trials[col]) == coverage[col], "structural measurement drift")
    counts = {"coverage": coverage}
    record = {}
    for k in ["named", "whole"]:
        counts[k], record[k] = check(root, k)
    validate(
        counts["named"]["count"] == coverage["single"]["any_receipt"]
        and counts["whole"]["count"] == coverage["single"]["any_object_receipt"],
        "channel counts",
    )
    return counts, record


if __name__ == "__main__":
    summary, detail = audit(Path(sys.argv[1]))
    if len(sys.argv) == 3:
        d = Path(sys.argv[2])
        d.mkdir()
        save(d / "summary.json", summary)
        save(d / "detail.json", detail)
    else:
        validate(
            load(Path(__file__).with_name("receipt-results.json")) == summary, "different summary"
        )
    print(summary["named"])
    print(summary["whole"])
