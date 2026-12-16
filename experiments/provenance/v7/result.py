"""Recount transition answers, including absence, separately from structural support."""

import json
import sys
from collections import Counter
from pathlib import Path

from delta import REQUEST, check, lines, read, sha
from records import data, decode, first_receipt, load_result
from synth_audit import check_log


def checked(d):
    index = read(d / "inputs/index.json")
    check(
        len(index) == 48
        and sha(d / "inputs/index.json")
        == "1ead19f0253459c57d6f3ca1b11650231b155ceda5d9ef0444a151ca2034a378",
        "fixture",
    )
    report = {}
    for group in ["before", "after"]:
        rows = read(d / group / "results.json")
        check(len(rows) == len(index) and {x["key"] for x in rows} == index.keys(), "cases")
        statuses = Counter()
        for row in rows:
            key = row["key"]
            meta = index[key]
            for side, field in [("reference", "reference"), ("text", "actual")]:
                wd = d / group / key / side
                answer = row[field]
                check(
                    (wd / "small.yml").read_text() == meta[side]
                    and sha(wd / "model.smv") == answer["model"],
                    "source",
                )
                if answer["status"] == "unsupported":
                    check(
                        group == "before"
                        and field == "actual"
                        and any(
                            x["code"] == "action-contract"
                            for x in read(wd / "model.smv.map.json")["ir"]["diagnostics"]
                        ),
                        "not diagnosed",
                    )
                else:
                    for method in ["bdd", "sat"]:
                        v = check_log(wd, method, answer["answers"][method])
                        check(
                            v
                            == {
                                "complete": True,
                                "save": meta["save"],
                                "receive": meta["receive"],
                                "read": meta["receive"],
                            },
                            "oracle",
                        )
            check(
                row["identical"] == (row["actual"]["model"] == row["reference"]["model"]), "compare"
            )
            statuses[row["actual"]["status"]] += 1
            statuses["equal_smv"] += int(row["identical"])
        report[group] = statuses
    return report


def answers(root, kind):
    d = root / "split-delta/confirm" / kind
    orig = root / "rollout/bench/confirm"
    rows = lines(orig / "reports.jsonl")
    ids = list(map(int, (d / "order").read_text().splitlines()))
    check((d / "commands").read_bytes() == REQUEST[kind], "query")
    paths = [d / "commands", d / "order", *[d / f"{i}.smv" for i in ids]]
    check(
        (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in paths),
        "pin",
    )
    counts = Counter()
    for i, log, item in data(d, ids):
        f = d / f"{i}.smv"
        check(rows[i]["solver"][kind] == sha(f) == sha(orig / kind / f.name), "model")
        rc = item["exit"]
        if kind == "load":
            counts[load_result(log, rc)["load"]] += 1
        else:
            obs = decode(kind, log, rc)
            counts[obs["invariant"]] += 1
            counts[obs["existence"] if rc == 0 else "unknown"] += 1
            if kind == "object" and rc == 0 and obs["existence"] == "present":
                counts["witness_rechecked"] += 1
                receipt = first_receipt(f.read_text(), log, rows[i]["graph"]["entries"])
                counts.update(receipt["labels"])
    return {"subjects": len(ids), "pin": sha(d / "SHA256SUMS"), "counts": counts}


if __name__ == "__main__":
    d = Path(sys.argv[1])
    report = {"control": checked(d)}
    for kind in REQUEST:
        if (d / "split-delta/confirm" / kind / "traces.tgz").is_file():
            report[kind] = answers(d, kind)
    print(report, flush=True)
    if set(REQUEST) <= report.keys():
        (d / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
