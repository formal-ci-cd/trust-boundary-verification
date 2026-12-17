"""Reference interleavings and generated-model checks. No source code from a workflow runs."""

import argparse
import subprocess
from collections import Counter
from itertools import product
from pathlib import Path

from checker16 import solve
from paired import get
from scan import digest, require, write


def reference(kind, skip, needs, replace, strict):
    # Enumerate action prefixes, not NuSMV states. A blocked producer cannot
    # prevent a consumer without needs from attempting a download.
    seen = set()
    answers = dict.fromkeys(
        [
            "initial",
            "available",
            "empty",
            "attempted",
            "missed",
            "saved",
            "early",
            "received",
            "linked",
        ],
        False,
    )

    def visit(a, b, exists=False, saved=False, receipt=False, used=False):
        state = (a, b, exists, saved, receipt, used)
        if state in seen:
            return
        seen.add(state)
        answers["initial"] = True
        if a == 0:
            for value in [False, True] if kind == "make" else [kind == "write"]:
                visit(1, b, value, saved, receipt, used)
        elif a == 1:
            if skip:
                visit(2, b, exists, False, receipt, used)
            else:
                answers["available" if exists else "empty"] = True
                if exists or not strict:
                    answers["attempted"] = True
                    answers["saved" if exists else "missed"] = True
                    visit(2, b, exists, exists, receipt, used)
        if b == 0 and (not needs or a == 2):
            visit(a, 1 if saved else -1, exists, saved, saved, used)
        if b == -1 and saved:
            answers["early"] = True
        if b == 1:
            answers["received"] = True
            visit(a, 2, exists, saved, receipt, receipt and not replace)
        if used:
            answers["linked"] = True

    visit(0, 0)
    return {k: "reach" if v else "unreachable" for k, v in answers.items()}


def design(out):
    out.mkdir()
    cases = {}
    for kind, skip, needs, replace, strict in product(
        ["write", "nothing", "make", "deleted"], *([[False, True]] * 4)
    ):
        key = kind + "-" + "".join(str(int(v)) for v in [skip, needs, replace, strict])
        d = out / key
        d.mkdir()
        lines = [
            "on: push",
            "jobs:",
            "  a:",
            "    runs-on: ubuntu-latest",
            "    steps:",
        ]
        source = {
            "write": ["echo ok > pkg"],
            "nothing": [],
            "make": ["make"],
            "deleted": ["echo ok > pkg", "rm pkg"],
        }[kind]
        lines.extend("      - run: " + step for step in source)
        lines.append("      - uses: actions/upload-artifact@v4")
        if skip:
            lines.append("        if: false")
        lines.extend(["        with: {name: group, path: pkg}", "  b:"])
        if needs:
            lines.append("    needs: a")
        lines.extend(
            [
                "    runs-on: ubuntu-latest",
                "    steps:",
                "      - uses: actions/download-artifact@v4",
                "        with: {name: group, path: dst}",
            ]
        )
        if replace:
            lines.append("      - run: echo other > dst/pkg")
        lines.append("      - run: cat dst/pkg")
        (d / "input.yml").write_text("\n".join(lines) + "\n")
        opts = {
            "assume_upload_present": strict,
            "trace_upload_presence": True,
            "upload_file_roots": [
                {"job": 0, "step": len(source), "path": "/workspace/pkg"}
            ],
            "operation_outcome": True,
            "trace_lineage": "object_0:pkg",
        }
        write(d / "scenario.json", opts)
        cases[key] = {
            "yaml": digest(d / "input.yml"),
            "scenario": digest(d / "scenario.json"),
            "expected": reference(kind, skip, needs, replace, strict),
        }
    write(out / "expected.json", cases)
    print("expected", digest(out / "expected.json"))


def check(args):
    root = args.design
    p = root / "expected.json"
    require(digest(p) == args.pin, "expectations")
    cases = get(p)
    require(len(cases) == 64, "case count")
    args.output.mkdir()
    rows = []
    for key, case in cases.items():
        source = root / key
        d = args.output / key
        d.mkdir()
        require(
            digest(source / "input.yml") == case["yaml"]
            and digest(source / "scenario.json") == case["scenario"],
            key,
        )
        cmd = [
            args.binary.resolve(),
            "compile",
            "input.yml",
            "--scenario",
            "scenario.json",
            "--output",
            (d / "model.smv").resolve(),
        ]
        with (d / "run.log").open("xb") as log:
            subprocess.run(
                cmd, cwd=source, check=True, stdout=log, stderr=subprocess.STDOUT
            )
        m = get(d / "model.smv.map.json")
        [row] = m["upload_presence"]
        [receipt] = m["member_receipts"]
        [use] = [
            r for r in m["use_sites"] if r["kind"] == "file-read" and r["job"] == 1
        ]
        require(receipt["destination"] == "/workspace/dst/pkg", key)
        terms = {
            "initial": "TRUE",
            "available": row["available"],
            "empty": row["empty"],
            "attempted": row["attempted"],
            "missed": f"({row['attempted']} & !object_0)",
            "saved": "object_0",
            "early": "(v16_prior & object_0)",
            "received": receipt["received"],
            "linked": m["lineage"]["reads"][use["symbol"]],
        }
        # Observe the actual execution of the download before object creation.
        # A missing object observed after the fact would conflate order with failure.
        observer = """VAR
  v16_prior : boolean;
ASSIGN
  init(v16_prior) := FALSE;
  next(v16_prior) := v16_prior | (!object_0 & actor = 2 & pc_j1 = s0 & !cancelled_j1 & !had_failure_j1);
"""
        by_method = {}
        for args.method in ["bdd", "sat"]:
            dest = d / args.method
            dest.mkdir()
            result = solve(args, key, d, dest, terms, observer)
            by_method[args.method] = result["answers"]
        rows.append(dict(key=key, **by_method, model=digest(d / "model.smv")))
    write(args.output / "answers.json", rows)
    report = {}
    for method in ["bdd", "sat"]:
        diff = []
        counter = Counter()
        for r in rows:
            for k, v in cases[r["key"]]["expected"].items():
                value = r[method][k]
                counter[value] += 1
                if value != v:
                    diff.append([r["key"], k, v, value])
        report[method] = {"cells": counter, "mismatches": diff}
        print(method, counter, len(diff), diff[:3])
    report["expectations"] = args.pin
    write(args.output / "results.json", report)
    require(
        not any(report[k]["mismatches"] for k in ["sat", "bdd"]), "review differences"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("design", type=Path)
    p.add_argument("--pin")
    p.add_argument("--binary", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--timeout", type=int, default=30)
    p.add_argument("--bound", type=int, default=20)
    args = p.parse_args()
    if args.pin:
        check(args)
    else:
        design(args.design)
