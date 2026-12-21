"""Read archived logs in place, without invoking the compiler or model checker."""

import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

from all158 import OBJECTS, REFERENCE, check, corpus, decode, record, sha, witness


def audit(z, labels, prior, d, out):
    check(sha(labels.read_bytes()) == REFERENCE, "reference")
    cases = corpus(z)
    expected = json.loads(labels.read_bytes())

    def rows(p):
        lines = p.read_bytes().splitlines()
        data = dict(map(json.loads, lines))
        check(len(lines) == len(data) == len(cases) and data.keys() == cases.keys(), p)
        return data

    old = rows(prior / "rows.jsonl")
    trials = rows(d / "trials.jsonl")
    check(
        {p.stem for p in d.glob("*.zip")} == cases.keys() == expected.keys(), "archives"
    )
    statuses = Counter()
    codes = Counter()
    positive = Counter()
    combinations = Counter()
    counts = Counter()
    traces = 0
    for k, r in trials.items():
        path = d / (k + ".zip")
        check(sha(path.read_bytes()) == r["archive"], k)
        with zipfile.ZipFile(path) as f:
            check(
                len(f.namelist()) == len(set(f.namelist())) and f.testzip() is None, k
            )

            def read(name):
                return json.loads(f.read(name))

            raw, opts, *_ = cases[k]
            check(
                tuple(raw)
                == tuple(
                    f.read(name)
                    for name in ("source.yml", "reader.yml", "settings.json")
                ),
                k,
            )
            cmd = read("cmd.json")
            check(
                cmd["args"]
                == [
                    "compile",
                    "source.yml",
                    "reader.yml",
                    "--scenario",
                    "settings.json",
                    "--trace-run-pair",
                    "0:1",
                    "--output",
                    "pair.smv",
                    "--trace-pr-placement",
                    "objects",
                    *opts,
                ]
                and cmd["code"] == 0
                and cmd["log"] == sha(f.read("compile.log")),
                k,
            )
            check(sha(f.read("pair.smv")) == r["model"] == old[k]["model"], k)
            check(
                sha(f.read("pair.smv.map.json"))
                == r["map"]
                == old[k]["evidence"]["pair.smv.map.json"],
                k,
            )
            fast, ctl = read("fast.json"), read("ctl.json")
            for doc in (fast, ctl):
                check(
                    doc["exit_code"] == 0 and doc["initial_states_nonempty"] is True, k
                )
            check(
                ctl["ctl_initial_states_nonempty"] is True
                and ctl["status"].startswith("completed-")
                and fast["status"] == "completed-safety-only",
                k,
            )
            body = f.read("ctl.log").decode()
            check(
                "No deadlock state exists" in body
                and not re.search(
                    r"\b(?:error|aborting|fatal|undefined)\b", body, re.IGNORECASE
                ),
                k,
            )
            result = ""
            for name in OBJECTS:
                [item] = re.findall(
                    r"^-- specification AG !" + name + r"\s+is (true|false)\s*$",
                    body,
                    re.MULTILINE,
                )
                [v] = [
                    p["value"]
                    for p in ctl["properties"]
                    if p["expression"] == "AG !" + name
                ]
                check(
                    v is (item == "true")
                    and fast["pr_stages"][name]
                    == ("unreachable" if v else "reachable"),
                    k,
                )
                result += "0" if v else "1"
            check(
                result
                == r["ctl"]
                == r["bdd"]
                == old[k]["bdd"]
                == expected[k]["expected"]
                == decode(f.read("fast.log").decode()),
                k,
            )
            check("01" not in result and ("trace" in r) == (result[2] == "1"), k)
            m = read("pair.smv.map.json")
            tags = sorted({x["code"] for x in m["ir"]["diagnostics"]})
            codes.update(tags)
            combinations[",".join(tags)] += 1
            if result[2] == "1":
                positive.update(tags)
                check(witness(zipfile.Path(f), m) == r["trace"], k)
                traces += 1
            statuses[ctl["status"]] += 1
            counts[result] += 1
    report = json.loads((d / "summary.json").read_bytes())
    check(
        report["reference"] == REFERENCE
        and counts == report["counts"]
        and traces == report["traces"]
        and all(
            report[x] == len(trials)
            for x in ("same_answers", "same_map", "same_smv", "n")
        ),
        "summary",
    )
    report.update(
        diagnostic_runs=codes,
        diagnostic_positive=positive,
        diagnostic_combinations=combinations,
    )
    report["ctl_status"] = statuses
    report["query_pairs"] = 4 * len(trials)
    print(report)
    record(out, report)


if __name__ == "__main__":
    audit(*map(Path, sys.argv[1:]))
