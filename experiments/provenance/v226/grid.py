"""Predictions for a single named direct prerequisite. No SMV inputs or outcomes."""

import sys
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v211"))
from design211 import encode, generate, require, sha

RESULTS = {
    "normal": "success",
    "tolerated": "success",
    "conflict": "failure",
    "omitted": "skipped",
    "cancel": "cancelled",
}
KINDS = ["implicit", "eq", "reverse", "neq", "step", "step_always"]


def form(status, word, kind):
    ref = "needs.prepare.result"
    eq = f"{ref} == '{word}'"
    test = {
        "implicit": eq,
        "eq": "always() && " + eq,
        "reverse": f"always() && '{word.upper()}' == {ref}",
        "neq": f"always() && {ref} != '{word}'",
        "step": eq,
        "step_always": "always() && " + eq,
    }[kind]
    step = kind.startswith("step")
    source = f"""name: Models
on: pull_request
permissions: {{contents: read}}
jobs:
  prepare:
    if: {str(status != "omitted").lower()}
    runs-on: ubuntu-latest
    steps:
      - run: echo fixed > log.txt
      - uses: actions/upload-artifact@v4
        with:
          name: logs
          path: log.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: {str(status == "tolerated").lower()}
        with:
          name: {"logs" if status in ("conflict", "tolerated") else "notes"}
          path: log.txt
  pack:
    needs: prepare
    if: {("always()" if step else test)}
    runs-on: ubuntu-latest
    steps:
      - run: echo fixed > bundle.txt
      - uses: actions/upload-artifact@v4
        if: {(test if step else "true")}
        with:
          name: bundle
          path: bundle.txt
"""
    files = generate("N", "C", False, "all", True)
    files["source.yml"] = source.encode()
    return files


def plan():
    out = {}
    for status, word, kind in product(
        RESULTS, ["success", "failure", "cancelled", "skipped"], KINDS
    ):
        actual = RESULTS[status]
        enabled = actual == word
        if kind == "neq":
            enabled = not enabled
        if kind == "implicit":
            enabled = enabled and actual == "success"
        f = form(status, word, kind)
        out[f"{status}-{word}-{kind}"] = {
            "args": [status, word, kind],
            "files": {k: sha(t) for k, t in f.items()},
            "expected": {
                "can": enabled,
                "also_without": not enabled,
                "save": enabled,
                "write": enabled,
                "ready": True,
            },
        }
    require(len(out) == 120, "population")
    return out


if __name__ == "__main__":
    d = plan()
    print(len(d), sha(encode(d)), sum(r["expected"]["can"] for r in d.values()))
