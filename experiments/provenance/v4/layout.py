"""Exact set of restored files at job completion, with a nonempty model check."""

import json
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fixtures import sha
from probe import decode, digest, load, require

REFS = ["v4", "v4.1.7", "v4.1.8", "v5", "v6", "v7", "v8"]
# Flags: omit right by skipping the producer, selector, merge, expected destination set.
CASES = {
    "name": (False, "name: left", False, "a"),
    "empty-name": (True, "name: ''", False, "one"),
    "single": (True, "", False, "one"),
    "two": (False, "", False, "AB"),
    "filter": (False, "pattern: lef*", False, "one"),
    "miss": (False, "pattern: other*", False, ""),
    "merge": (False, "", True, "ab"),
    "merge-one": (True, "", True, "a"),
}
FILES = {"a": "out/a.txt", "b": "out/b.txt", "A": "out/left/a.txt", "B": "out/right/b.txt"}


def prepare(p):
    p.mkdir()
    rows = {}
    for ref in REFS:
        for key, (skip, selector, merge, expected) in CASES.items():
            if expected == "one":
                expected = "A" if ref.startswith("v4") else "a"
            src = f"""on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: |
          echo amber > a.txt
          echo blue > b.txt
      - uses: actions/upload-artifact@v4
        with:
          name: left
          path: a.txt
      - uses: actions/upload-artifact@v4
        if: {str(not skip).lower()}
        with:
          name: right
          path: b.txt
  fetch:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@{ref}
        with:
          path: out
          merge-multiple: {str(merge).lower()}
          {selector}
"""
            for file in FILES.values():
                src += f"      - if: false\n        run: cat {file}\n"
            label = ref + "-" + key
            (p / (label + ".yml")).write_text(src)
            rows[label] = {"sha": sha(src.encode()), "files": expected}
    (p / "expect.json").write_text(json.dumps(rows, sort_keys=True, indent=2))
    print(digest(p / "expect.json"))


def one(label, row, binary, src, out, method):
    d = out / label
    d.mkdir()
    shutil.copyfile(src / (label + ".yml"), d / "main.yml")
    require(digest(d / "main.yml") == row["sha"], "case")
    (d / "opts.json").write_text(
        '{"operation_outcome":true,"cache_inventory_complete":true,"runs":[{"run":"run0","event":"push"}]}'
    )
    subprocess.run(
        [
            binary,
            "compile",
            "main.yml",
            "--scenario",
            "opts.json",
            "--trace-member-receipts",
            "--output",
            "model.smv",
        ],
        cwd=d,
        capture_output=True,
        check=True,
    )
    m = load(d / "model.smv.map.json")
    supported = any(op["kind"] == "Download" for op in m["ir"]["jobs"][1]["steps"][0]["operations"])
    prefix = "pc_j1 = done & object_0"
    names = {k: "file_j1_v" + ("/workspace/" + path).encode().hex() for k, path in FILES.items()}
    require(set(names.values()) <= m["variables"].keys(), "file missing")
    wanted = " & ".join(("" if k in row["files"] else "!") + v for k, v in names.items())
    q = {
        "done": prefix,
        "exact": prefix + " & (" + wanted + ")",
        "wrong": prefix + " & !(" + wanted + ")",
    }
    (d / "test.smv").write_text(
        (d / "model.smv").read_text()
        + "\nDEFINE\n"
        + "".join("  test_" + k + " := " + expr + ";\n" for k, expr in q.items())
    )
    engine, inv = (
        ("go", "check_invar")
        if method == "bdd"
        else ("go_bmc", "check_invar_bmc_inc -a zigzag -k 24")
    )
    cmds = [
        "read_model -i test.smv",
        engine,
        "echo BEGINV4",
        *[inv + ' -p "' + v + '"' for v in ["FALSE", *["!test_" + k for k in q]]],
        "echo ENDV4",
        "quit",
        "",
    ]
    req = "\n".join(cmds).encode()
    (d / "commands").write_bytes(req)
    p = subprocess.run(
        ["NuSMV", "-int"],
        check=False,
        input=req,
        cwd=d,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=90,
    )
    (d / "answer.log").write_bytes(p.stdout)
    require(p.returncode == 0, "process failed")
    answers = decode(p.stdout, list(q))
    return {
        "supported": supported,
        "answers": answers,
        "model": digest(d / "test.smv"),
        "log": sha(p.stdout),
        "ok": supported and answers == {"done": True, "exact": True, "wrong": False},
    }


def run(binary, src, out, method):
    require(method in ["bdd", "sat"] and digest(src / "expect.json") == PIN, "input")
    rows = load(src / "expect.json")
    out.mkdir()
    with ThreadPoolExecutor(4) as pool:
        ans = dict(
            zip(
                rows,
                pool.map(lambda k: one(k, rows[k], binary, src, out, method), rows),
                strict=True,
            )
        )
    (out / "results.json").write_text(
        json.dumps({"binary": digest(binary), "method": method, "rows": ans}, indent=2)
    )
    print(Counter((v["supported"], v["ok"]) for v in ans.values()))


PIN = "90dc9ea43143389834180b10d6d34e8713bc7a0b2f5578cef003bc8225b30654"
if __name__ == "__main__":
    if len(sys.argv) == 2:
        prepare(Path(sys.argv[1]))
    else:
        run(*(Path(x).resolve() for x in sys.argv[1:4]), sys.argv[4])
