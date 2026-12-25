"""Recount the anonymous tables, optionally exercise the lexer on made-up inputs."""

import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

D = Path(__file__).parent
PINS = {
    "summary.json": "68c604f6166045d8848b48511f4c658469a1f0f5c54639f953537e1c56d2c415",
    "syntax390.py": "cde11c0617e67f4e4e9feee58ce7154364e6f2fae91246adb988edb6e1632f18",
}


def check(flag):
    if not flag:
        raise ValueError("structural comparison failed")


def aggregate():
    for file, digest in PINS.items():
        check(sha256((D / file).read_bytes()).hexdigest() == digest)
    data = json.loads((D / "summary.json").read_bytes())
    totals = data["inventory"]
    for source in ("../v384/isolated.json", "../v389/isolate.json"):
        old = json.loads((D / source).read_bytes())
        counts = Counter()
        for v in old["arguments"].values():
            counts.update(v)
        check(
            old["totals"]["roots"] == totals["roots"]
            and old["totals"]["positions"] == totals["positions"]
        )
        check(
            counts["calls"] == totals["calls"]
            and counts["empty"] == totals["calls without arguments"]
        )
        check(counts["values fixed text"] == totals["fixed arguments"])
        check(
            sum(v for k, v in counts.items() if k.startswith("values "))
            == totals["argument values"]
        )
    rows = data["occurrences"]
    for key, group in [
        ("internal conditions", ["internal if", "guarded step", "if operands"]),
        ("dynamic arguments", ["dynamic argument", "dynamic use"]),
        ("caller conditions", ["caller if"]),
        ("calls", ["caller rule"]),
        ("definitions", ["role"]),
    ]:
        check(all(sum(rows[name].values()) == totals[key] for name in group))
    for name in ("internal if", "caller rule", "dynamic argument", "matrix field"):
        labels = Counter()
        for key, n in rows[name].items():
            labels[key.split(" / ", 1)[0]] += n
        print(name, dict(labels))
    count = sum(
        n for k, n in rows["dynamic argument"].items() if k.endswith(" / matrix")
    )
    check(
        count == 18
        and all(
            sum(rows[k].values()) == count
            for k in [
                "matrix field",
                "matrix source",
                "matrix recipient",
                "matrix call",
            ]
        )
    )
    print(totals)


def synthetic():
    from syntax390 import condition, matrix_source, split

    for text, kind in [
        ("   ${{ matrix.color }}   ", "single"),
        ("memo-${{ matrix.color }}", "embedded"),
        ("${{ matrix.color }}-memo", "embedded"),
        ("${{ '}}' }}", "single"),
        ("${{ 'it''s' }}-${{ matrix.color }}", "multiple"),
        ("${{ bad", "unknown"),
    ]:
        check(split(text)[1] == kind)
    check(
        condition("inputs.color == 'steps.a.outputs.b || x'")
        == ("string comparison", "input")
    )
    src = {"jobs": {"a": {"strategy": {"matrix": {"include": [{"color": "red"}, {}]}}}}}
    check(
        matrix_source(src, {"site": "jobs.a.steps[0]"}, "matrix.color")
        == ("literal include only", "dot some include rows")
    )
    print("synthetic controls: 8 passed")


if __name__ == "__main__":
    aggregate()
    if "--synthetic" in sys.argv:
        synthetic()
