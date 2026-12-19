"""Closed controls for conditional single-file naming. Never execute the synthetic steps."""

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v35"))
from measure import assess, digest, named, read, recipes, require, write

TEMPLATE = """on: pull_request
jobs:
  produce:
    runs-on: ubuntu-latest
    steps:
      - run: make
      - uses: actions/upload-artifact@v4
        with:
          name: example
          path: out/pkg
  receive:
    needs: produce
    permissions:
      contents: write
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: example
          path: dest
      - run: make
      - run: cat answer.txt
"""


def design(bits):
    gen, save, load, write_access, reads, keep, supply = bits
    text = TEMPLATE
    for condition, token in [
        (gen, "run: make"),
        (save, "uses: actions/upload-artifact@v4"),
        (load, "uses: actions/download-artifact@v4"),
    ]:
        if not condition:
            text = text.replace(token, "if: false\n        " + token, 1)
    if not write_access:
        text = text.replace("contents: write", "contents: read")
    if not keep:
        text = text.replace(
            "      - run: cat", "      - run: echo blue > answer.txt\n      - run: cat"
        )
    flags = [
        "--branch-upload-kind",
        "--trace-lineage",
        "object_0:pkg",
        "--lineage-receipt",
        "1:0",
        "--l2-site",
        "1:2" if keep else "1:3",
        "--trace-write-scope",
        "contents",
        "--opaque-flow",
        "per-output",
    ]
    if not reads:
        flags.append("--no-opaque-reads")
    if supply:
        flags.append("--assume-upload-input")
    saved = gen and save
    receipt = saved and load
    expected = dict(
        initial=True,
        start=True,
        attempted=save and (gen or not supply),
        producer_done=not (supply and save and not gen),
        saved=saved,
        typed=receipt,
        untyped=receipt,
        disagree=False,
        derived=receipt and write_access and reads and keep,
        leak=False,
    )
    return {
        "text": text,
        "flags": flags,
        "expected": {k: "reach" if v else "unreachable" for k, v in expected.items()},
    }


def one(args, row):
    code, plan = row
    d = args.output / code
    model = d / "model.smv"
    if not args.audit:
        d.mkdir()
        (d / "input.yml").write_text(plan["text"])
        command = [
            args.binary.resolve(),
            "compile",
            "input.yml",
            "--output",
            "model.smv",
            *plan["flags"],
        ]
        compiled = named.run_process(command, d, d / "compile.log", None, 60)
        require(compiled["exit"] == 0, "compile " + code)
    require((d / "input.yml").read_text() == plan["text"], "input " + code)
    m = read(d / "model.smv.map.json")
    kind = m["upload_kind_conditions"]["object_0"]
    [obj] = m["object_receipts"]
    [member] = m["member_receipts"]
    require(
        member["object"] == obj["object"] == "object_0"
        and member["destination"] == "/workspace/dest/pkg"
        and m["primary_property"] == "no_l2_target"
        and m["l2_target"]["scope"] == "contents",
        "binding",
    )
    event = obj["received"]
    has = member["received"]
    q = {
        "initial": "TRUE",
        "start": "pc_j0 = s0",
        "attempted": "(outcome_j0_s1 = v73756363657373 | outcome_j0_s1 = v6661696c757265)",
        "producer_done": "pc_j0 = done",
        "saved": "object_0",
        "typed": f"({kind} & {has})",
        "untyped": f"(!{kind} & {event})",
        "disagree": f"({has} xor ({kind} & {event}))",
        "derived": "l2_target",
        "leak": f"(l2_target & !{kind})",
    }
    require(list(q) == list(plan["expected"]), "terms")
    answers = {}
    for method in ("sat", "backward"):
        t = d / method
        if not args.audit:
            t.mkdir()
            write(
                t / "row.json", named.check(t, model, q, method, 24, args.limit, True)
            )
        recipes.parse(
            (t / "commands").read_text(), q.keys(), 24 if method == "sat" else 0, True
        )
        status = assess.verify_direct(t, model, q, True)
        answers[method] = status
        print(code, method, "ok" if status == plan["expected"] else status, flush=True)
    return {"sha": digest(model), "answers": answers}


def main(args):
    cases = {
        "".join(map(str, map(int, x))): design(x)
        for x in product((False, True), repeat=7)
    }
    if args.mini:
        cases = {
            k: cases[k]
            for k in (
                "1111110",
                "1111100",
                "1101111",
                "0111110",
                "1111010",
                "0111111",
                "1011111",
            )
        }
    if not args.audit:
        args.output.mkdir()
        write(args.output / "plan.json", cases)
    require(read(args.output / "plan.json") == cases, "frozen plan")
    with ThreadPoolExecutor(max_workers=8) as pool:
        records = dict(
            zip(cases, pool.map(lambda kv: one(args, kv), cases.items()), strict=True)
        )
    methods = {}
    for method in ("sat", "backward"):
        counts = Counter()
        diff = []
        for k, row in records.items():
            for query, value in row["answers"][method].items():
                counts[value] += 1
                if value != cases[k]["expected"][query]:
                    diff.append([k, query, value])
        statuses = Counter()
        derived = Counter()
        for k, row in records.items():
            observed = row["answers"][method]
            category = {
                ("reach", "reach"): "attempted",
                ("unreachable", "reach"): "skipped",
                ("unreachable", "unreachable"): "blocked",
            }.get((observed["attempted"], observed["producer_done"]), "unresolved")
            statuses[category] += 1
            derived[category + "/" + observed["derived"]] += 1
        methods[method] = dict(
            counts=counts, differences=diff, scenarios=statuses, conditional_l2=derived
        )
    summary = {
        "models": len(cases),
        "queries": sum(len(x["expected"]) for x in cases.values()),
        "plan": digest(args.output / "plan.json"),
        "methods": methods,
    }
    if not args.audit:
        write(args.output / "records.json", records)
        write(args.output / "summary.json", summary)
    require(
        records == read(args.output / "records.json")
        and summary == read(args.output / "summary.json"),
        "summary",
    )
    print(json.dumps(summary)[:620])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, default=120)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--mini", action="store_true")
    main(parser.parse_args())
