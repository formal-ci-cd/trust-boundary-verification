"""Predeclared synthetic matrices. One policy per input, one flag per expanded job."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def cases():
    yield "direct", [True, False], "matrix.x", "10"
    yield "literal", [True], "false", "0"
    yield "text", ["linux", "LINUX", "mac"], "matrix.x == 'Linux'", "110"
    yield "neg", ["a", "b", "C"], "matrix.x != 'a' && matrix.x != 'c'", "010"
    yield "substr", ["Dev-X", "dev", "X", ""], "contains(matrix.x, 'DEV')", "1100"
    yield (
        "types",
        [0, False, "", None, "false", "0", True],
        "matrix.x == false",
        "1111010",
    )
    yield "strings", [True, "true", "TRUE", 1, "1"], "matrix.x == 'true'", "01100"
    yield "numbers", [1, "1", False, True, "beta"], "matrix.x != 1", "00101"
    yield (
        "quote",
        ["A,||", "O'Reilly", "}}", "x"],
        "contains('A,|| O''Reilly }}', matrix.x)",
        "1110",
    )
    yield "truth", [0, "0", False, "false", None, "", True], "!matrix.x", "1010110"
    yield "logic", ["A", "B", "C"], "matrix.x == 'a' || matrix.x == 'B' && false", "100"
    yield (
        "group",
        ["A", "B", "C"],
        "!(matrix.x == 'A' || contains(matrix.x, 'b'))",
        "001",
    )
    yield "nested", [{"tag": "A"}, {"tag": "B"}], "matrix.x.tag == 'a'", "10"
    yield "primitive", [True, False, 42], "contains('True-42', matrix.x)", "101"
    yield "data", ["' || true || '", "x"], "matrix.x == 'x'", "01"
    yield "nonbool", ["false"], "matrix.x || true", None
    yield "runtime", ["x"], "github.event_name == 'push'", None
    yield "unselected", ["x"], "true || needs.a.outputs.soft", None
    yield "partial", [{"tag": "x"}, {"other": "x"}], "matrix.x.tag == 'x'", None
    yield "object", [{"a": 1}], "matrix.x == 'a'", None
    yield "collection", [["a", "b"]], "contains(matrix.x, 'a')", None
    yield "template", ["${{ true }}"], "matrix.x == 'true'", None
    yield "multi", [True], "matrix.x }}${{ true", None
    yield "badquote", ["x"], 'matrix.x == "x"', None
    yield "badcall", ["x"], "contains(matrix.x)", None
    yield "malformed", ["x"], "matrix.x == 'x' ||", None
    yield "ambiguous", ["01"], "matrix.x == 1", None
    yield "overflow", [9007199254740992], "matrix.x == 9007199254740992", None
    yield "unicode", ["Å"], "matrix.x == 'å'", None


def check(binary, name, axis, expr):
    with tempfile.TemporaryDirectory() as directory:
        src = Path(directory) / "input.yml"
        smv = src.with_suffix(".smv")
        src.write_text(
            "on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n"
            f"    strategy:\n      matrix:\n        x: {json.dumps(axis, ensure_ascii=False)}\n"
            "    continue-on-error: ${{ " + expr + " }}\n"
            "    steps:\n      - run: echo hello\n"
        )
        result = subprocess.run(
            [binary, "compile", src, "--output", smv],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode:
            if "unsupported-job-failure-policy" in result.stderr:
                return None
            raise RuntimeError(name, result.stderr)
        jobs = json.loads(smv.with_suffix(".smv.map.json").read_text())["ir"]["jobs"]
        flags = [job.get("continue_on_error", False) for job in jobs]
        if any(type(flag) is not bool for flag in flags):
            raise ValueError(name, flags)
        return "".join("1" if flag else "0" for flag in flags)


def main(before, after):
    rows = {}
    for name, axis, expr, expected in cases():
        if name in rows or (expected is not None and len(expected) != len(axis)):
            raise ValueError(name)
        rows[name] = {
            "expected": expected,
            "before": check(before, name, axis, expr),
            "after": check(after, name, axis, expr),
        }
    print(json.dumps(rows, sort_keys=True, indent=2))
    if any(r["expected"] != r["after"] for r in rows.values()):
        raise SystemExit("post-change mismatch")


if __name__ == "__main__":
    main(*sys.argv[1:])
