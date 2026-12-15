"""Check default-mode compatibility after opt-in compiler extensions."""

import sys
from pathlib import Path

from cohort_v3 import load, digest, lines
from consistency_audit import validate
from levels import save


def remove_logs(row):
    return {k: v for k, v in row.items() if k != "log"}


def audit(root, out):
    base = lines(root / "accepted/rows.jsonl")
    replay = lines(out / "accepted/rows.jsonl")
    validate(
        len(base) == len(replay) == 500 and [x["id"] for x in replay] == list(range(500)),
        "wrong sample",
    )
    validate(list(map(remove_logs, base)) == list(map(remove_logs, replay)), "changed translation")
    n = sum(x["status"] == "converted" for x in replay)
    compiler = load(out / "accepted/summary.json")["compiler"]
    validate(compiler == digest(root / "objects"), "unexpected final binary")
    old = load(root / "call-only/records.json")
    partial = load(out / "call-only/records.json")
    validate(len(old) == len(partial) == 15, "partial count")
    for a, b in zip(old, partial, strict=True):
        validate(
            dict(a, edge=remove_logs(a["edge"])) == dict(b, edge=remove_logs(b["edge"])),
            "partial control drift",
        )
    for name in ("invariants", "receipt3", "whole"):
        for key in ("SHA256SUMS", "records.json"):
            validate(
                digest(root / name / key) == digest(out / name / key), "observation manifest drift"
            )
        for line in (out / name / "SHA256SUMS").read_text().splitlines():
            h, f = line.split()
            validate(h == digest(out / name / f), "file drift")
    validate(
        load(root / "scope2/observations.json") == load(out / "scope2/observations.json"),
        "scope changed",
    )
    relay = load(out / "confirmed.json")
    validate(
        relay == dict(load(root / "confirmed.json"), compiler=compiler) and relay["rebuilt"] == 168,
        "relay drift",
    )
    bdd = load(out / "final-set/results.json")
    sat = load(out / "final-sat/sat.json")["results"]
    validate(bdd.keys() == sat.keys() and len(bdd) == 24, "contrast cohort changed")
    for counts, ref in [
        (bdd, load(root / "final-set/results.json")),
        (sat, load(root / "final-sat/sat.json")["results"]),
    ]:
        validate(
            ref.keys() == counts.keys()
            and all(remove_logs(counts[k]) == remove_logs(ref[k]) for k in ref),
            "contrast changed",
        )
    comparisons = 0
    for k, entry in sat.items():
        validate(not entry["diff"] and not bdd[k]["differences"], "contrast answer drift")
        validate(
            all(v == bdd[k]["answers"][q] for q, v in entry["sat"].items()), "different answer"
        )
        comparisons += len(entry["sat"])
    validate(comparisons == 632, "probe count")
    historical = load(out / "pins.json")
    validate(
        len(historical) == 22
        and historical == load(Path(__file__).with_name("archive-comparison.json")),
        "archive comparison drift",
    )
    return dict(
        compiler=compiler,
        inputs=len(replay),
        same_smv=n,
        same_rejections=len(replay) - n,
        partial=len(partial),
        rebuilt=relay["rebuilt"],
        new_answers=comparisons,
        added_cases=len(sat),
        historical_comparisons=len(historical),
        observation_models={
            k: len(list((out / k).glob("*.smv"))) for k in ["invariants", "receipt3", "whole"]
        },
    )


if __name__ == "__main__":
    report = audit(Path(sys.argv[1]), Path(sys.argv[2]))
    if len(sys.argv) > 3:
        save(Path(sys.argv[3]), report)
    else:
        validate(
            report == load(Path(__file__).with_name("compatibility.json")),
            "final verification drift",
        )
    print(report)
