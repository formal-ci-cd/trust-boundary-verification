"""Compare findings as multisets, never converting a missing result to zero."""

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

from prepare185 import V, digest, dump, need, prepare

sys.path.insert(0, str(V / "v168"))
from assess import signals, signature
from panel import read

METHODS = ["zizmor", "default", "broad"]
PROPS = ["p2", "write", "separate", "branch"]
DIMS = ["guard", "continue", "accept", "write"]
RULE_SETS = {
    "default": "76b57417ca80668b1cca88b56467b6e003162f8d3a76bc91d718d2d6a847a4bd",
    "broad": "da3824035b99f30b7906a0b29254702cac43bfb237f7c6196c788488c6f5aede",
}


def check_coverage(run, suite, case):
    files = {".github/workflows/" + n for n in ("source.yml", "reader.yml")}
    if suite == "zizmor":
        # SARIF has no extraction inventory here. Bind each reported location
        # to its input directory, without requiring a finding on either file.
        for result in run["results"]:
            need(result["locations"], "empty location")
            for loc in result["locations"]:
                uri = Path(loc["physicalLocation"]["artifactLocation"]["uri"])
                need(
                    len(uri.parts) >= 4
                    and uri.parts[-4] == case
                    and "/".join(uri.parts[-3:]) in files,
                    "zizmor case",
                )
        return
    ids = sorted(rule["id"] for rule in run["tool"]["driver"]["rules"])
    need(digest("\n".join(ids).encode()) == RULE_SETS[suite], "CodeQL rule IDs")
    extracted = [
        loc["physicalLocation"]["artifactLocation"]["uri"]
        for call in run["invocations"]
        for note in call["toolExecutionNotifications"]
        if note["descriptor"]["id"]
        == "actions/diagnostics/successfully-extracted-files"
        for loc in note["locations"]
    ]
    need(sorted(extracted) == sorted(files), "CodeQL extraction")


def checked_signals(path, suite, case, size=None):
    [run] = read(path.read_bytes())["runs"]
    check_coverage(run, suite, case)
    return signals(path, "zizmor" if suite == "zizmor" else "codeql", size)


def evaluate(roots, d):
    cases = prepare(d, True)
    need(
        (roots / "plan.json").read_bytes() == (d / "plan.json").read_bytes(),
        "input registry",
    )
    answers = read((roots / "answers.json").read_bytes())
    z = read((d / "zizmor.json").read_bytes())
    need(z["runs"].keys() == {v["scanner"] for v in cases.values()}, "zizmor registry")
    detail = {}
    for k, r in cases.items():
        actual = answers[k]["answers"]
        need(actual == r["expected"], k)
        need(
            answers[k]["sha"]
            == digest((roots / "nested" / k / "ctl.log").read_bytes()),
            k,
        )
        j = r["scanner"]
        cd = d / "codeql" / j
        lines = [l.split() for l in (cd / "hashes.txt").read_text().splitlines()]
        need(
            len(lines) == 2
            and {n: h for h, n in lines}
            == {f"/tmp/{j}/.github/workflows/{n}": h for n, h in r["hashes"].items()},
            k,
        )
        need(z["runs"][j]["status"] == 0, "zizmor")
        obs = {"zizmor": checked_signals(d / "zizmor" / (j + ".sarif"), "zizmor", j)}
        for suite, n in [("default", 17), ("broad", 27)]:
            need(
                (cd / (suite + ".ok")).is_file()
                and "CodeQL scanned 2 out of 2 GitHub Actions files"
                in (cd / (suite + ".log")).read_text(),
                suite,
            )
            obs[suite] = checked_signals(cd / (suite + ".sarif"), suite, j, n)
        answer = {n: actual[n] for n in ("p2", "write", "branch")}
        answer["separate"] = actual["old"] and actual["new"]
        detail[k] = {"answer": answer, "dimension": r["dimensions"], "calls": obs}
    return summarize(detail, z["binary"]), detail


def summarize(detail, binary):
    results = {}
    for method in METHODS:
        groups = {}
        for row in detail.values():
            pattern = json.dumps(signature(row["calls"][method]), sort_keys=True)
            c = groups.setdefault(pattern, Counter())
            c["n"] += 1
            for key in PROPS:
                c[key] += row["answer"][key]
        results[method] = {
            "groups": groups,
            "spans": len({json.dumps(v["calls"][method]) for v in detail.values()}),
        }
    comparisons = {k: Counter() for k in DIMS}
    joint = {key: Counter() for key in PROPS}
    for left, right in combinations(detail.values(), 2):
        diff = [
            n
            for n, a, b in zip(DIMS, left["dimension"], right["dimension"], strict=True)
            if a != b
        ]
        if len(diff) != 1:
            continue
        c = comparisons[diff[0]]
        c["pairs"] += 1
        changed = left["calls"] != right["calls"]
        for key in PROPS:
            diff_answer = left["answer"][key] != right["answer"][key]
            c[key] += diff_answer
            joint[key][
                "answer_"
                + ("changed" if diff_answer else "same")
                + "_alerts_"
                + ("changed" if changed else "same")
            ] += 1
        for method in METHODS:
            a, b = left["calls"][method], right["calls"][method]
            c[method] += signature(a) != signature(b)
            c[method + "_span"] += a != b
    need(sum(v["pairs"] for v in comparisons.values()) == 108, "one-factor pairs")
    return {
        "panel": len(detail),
        "summary": results,
        "comparisons": comparisons,
        "paired_changes": joint,
        "zizmor": binary,
    }


if __name__ == "__main__":
    out, detail = evaluate(*map(Path, sys.argv[1:3]))
    p = Path(sys.argv[2]) / "detail.json"
    if not p.exists():
        dump(p, detail)
    need(detail == read(p.read_bytes()), "detail")
    if len(sys.argv) == 4:
        dump(Path(sys.argv[3]), out)
    else:
        need(
            out == read(Path(__file__).with_name("results.json").read_bytes()),
            "summary",
        )
        need(detail == read(Path(__file__).with_name("rows.json").read_bytes()), "rows")
    print(out)
