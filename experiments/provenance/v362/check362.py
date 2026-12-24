"""Check complete, small synthetic models; no workflow or action is executed."""

import gzip
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from constants362 import HELPERS, controls, need, queries, switch, transform

HERE = Path(__file__).resolve().parent
COMPILER = "8b23c253d7d60b4e5a2f4bd628e21d6667c9fa4c0dd3c98a40835fe0bb41a02f"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
CASES = ("toggle", "receive", "skip", "counterexample")
PROBE = "CTLSPEC NAME observed_transfer := EF transfer;\n"
SOURCE = """name: Notes
on: push
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo notes > note.txt
      - uses: actions/upload-artifact@v4
        with: {name: report, path: note.txt}
"""
READER = """on:
  workflow_run:
    workflows: [Notes]
    types: [completed]
permissions:
  actions: read
  contents: read
jobs:
  view:
    if: github.event.workflow_run.conclusion == 'success'
    runs-on: ubuntu-latest
    steps:
      - if: ENABLE
        uses: actions/download-artifact@v4
        with:
          name: report
          path: received
          run-id: ${{ github.event.workflow_run.id }}
          github-token: ${{ github.token }}
"""
SETTINGS = {
    "runs": [
        {"run": "run0", "event": "push", "fork": False},
        {"run": "run1", "event": "workflow_run", "workflow_present": True},
    ],
    "operation_outcome": True,
    "disable_cancel_input": True,
    "repository_default_write": False,
    "send_write_tokens": False,
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def frozen(obj):
    return (json.dumps(obj, sort_keys=True, indent=2) + "\n").encode()


def model(compiler, d, case):
    if case in ("toggle", "counterexample"):
        return switch(case == "counterexample")
    (d / "source.yml").write_text(SOURCE)
    (d / "reader.yml").write_text(
        READER.replace("ENABLE", str(case == "receive").lower())
    )
    (d / "settings.json").write_bytes(frozen(SETTINGS))
    subprocess.run(
        [
            compiler,
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        cwd=d,
        check=True,
        timeout=30,
        stdout=subprocess.DEVNULL,
    )
    text = (d / "pair.smv").read_text()
    mapping = json.loads((d / "pair.smv.map.json").read_bytes())
    need(queries(text) == mapping["properties"], "compiler properties")
    return text + PROBE


def run(solver, d, text):
    d.mkdir()
    (d / "model.smv").write_text(text)
    commands = [
        "echo BEGIN362",
        "read_model -i model.smv",
        "go",
        "check_fsm",
        "compute_reachable",
        "print_reachable_states",
        "write_order -o order.txt",
        "echo MARK362_0",
        'check_ctlspec -p "FALSE"',
    ]
    for i, name in enumerate(queries(text), 1):
        commands.extend((f"echo MARK362_{i}", f"check_ctlspec -P {name}"))
    commands.extend(("echo MARK362_end", "quit -x"))
    script = "\n".join(commands) + "\n"
    (d / "request.txt").write_text(script)
    result = subprocess.run(
        [solver, "-dcx", "-int"],
        input=script.encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=d,
        timeout=60,
        check=False,
    )
    (d / "raw.log").write_bytes(result.stdout)
    need(result.returncode == 0, "solver exit")
    raw = result.stdout.decode()
    need(
        not re.search(r"\b(error|undefined|aborted|fatal)\b", raw, re.IGNORECASE),
        "solver diagnostic",
    )
    [header] = re.finditer(r"^(?:NuSMV > )+BEGIN362[ \t]*$", raw, re.MULTILINE)
    return {
        "exit": result.returncode,
        "raw_sha256": sha(result.stdout),
        "log": raw[header.end() :],
        "order": (d / "order.txt").read_text().splitlines(),
    }


def parse(text, receipt):
    log = receipt["log"]
    need(receipt["exit"] == 0 and "No deadlock state exists" in log, "totality")
    need(
        not re.search(r"\b(error|undefined|aborted|fatal)\b", log, re.IGNORECASE),
        "diagnostic",
    )
    [size] = re.findall(r"reachable states: (\S+)", log)
    need(size.isdigit() and 0 < int(size) < 10**6, "inexact state display")
    specs = [("init_nonempty_probe", "FALSE"), *queries(text).items()]
    # NuSMV prints the two nested toy checks without the parentheses round EX/EF.
    printed = {
        f"AG (({op} x) & ({op} !x))": f"AG ({op} x & {op} !x)" for op in ("EF", "EX")
    }
    windows = re.split(
        r"^(?:NuSMV > )+MARK362_(\d+|end)[ \t]*$", log, flags=re.MULTILINE
    )
    need(
        windows[1::2] == [*(str(i) for i in range(len(specs))), "end"], "query windows"
    )
    answers = {}
    for (name, expr), part in zip(specs, windows[2:-1:2], strict=True):
        [(statement, answer)] = re.findall(
            r"-- specification (.+?) +is (true|false)\s*$", part, re.MULTILINE
        )
        need(statement == printed.get(expr, expr), "specification mismatch")
        answers[name] = answer == "true"
    need(
        len(answers) == len(specs) == log.count("-- specification ")
        and not answers.pop("init_nonempty_probe"),
        "initial set or answer count",
    )
    order = receipt["order"]
    need(order and len(order) == len(set(order)), "bit order")
    return {
        "states": int(size),
        "answers": answers,
        "sha256": sha(text.encode()),
        "bits_including_inputs": len(order),
    }


def pair(case, before):
    if case == "counterexample":
        need(before == switch(True), "negative source")
        return switch(True, True)
    if case == "toggle":
        need(before == switch(), "positive source")
    else:
        need(before.endswith(PROBE), "transfer probe")
    return transform(before)


def analyze(data):
    need(
        data["solver"] == SOLVER
        and data["compiler"] == COMPILER
        and set(data["cases"]) == set(CASES),
        "scope",
    )
    rows = {}
    for case, rec in data["cases"].items():
        before = rec["source"]
        after = pair(case, before)
        need(queries(after) == queries(before), "query preservation")
        a = parse(before, rec["original"])
        b = parse(after, rec["projected"])
        removed = {
            f"{field}.{i}"
            for field in HELPERS
            for i in range(3 if field == "event_literals" else 1)
        }
        order = rec["original"]["order"]
        need(
            removed <= set(order)
            and [v for v in order if v not in removed] == rec["projected"]["order"],
            "bit names or order",
        )
        need(a["states"] == 10 * b["states"], "ratio")
        changed = [k for k, v in a["answers"].items() if b["answers"][k] != v]
        if case in ("toggle", "counterexample"):
            need(
                b["states"] == 2
                and not a["answers"]["both_next"]
                and not a["answers"]["unchanging"],
                case,
            )
            need(
                b["answers"]["both_later"]
                and b["answers"]["both_next"] == (case == "counterexample"),
                case,
            )
        else:
            need(a["answers"]["observed_transfer"] == (case == "receive"), case)
        if case == "counterexample":
            need("both_next" in changed, "unsafe control did not flip")
        else:
            need(not changed, "changed positive CTL")
        rows[case] = {"original": a, "projected": b, "changed": changed}
    return {
        "rows": rows,
        "rejected": controls(),
        "solver": SOLVER,
        "compiler": COMPILER,
        "certificate": sha(frozen(data)),
    }


def trial(path, compiler, solver):
    need(
        sha(compiler.read_bytes()) == COMPILER and sha(solver.read_bytes()) == SOLVER,
        "binaries",
    )
    path.mkdir()
    data = {"solver": SOLVER, "compiler": COMPILER, "cases": {}}
    for case in CASES:
        d = path / case
        d.mkdir()
        before = model(compiler, d, case)
        after = pair(case, before)
        data["cases"][case] = {
            "source": before,
            "original": run(solver, d / "original", before),
            "projected": run(solver, d / "projected", after),
        }
    result = analyze(data)
    (path / "proof.json.gz").write_bytes(gzip.compress(frozen(data), mtime=0))
    (path / "results.json").write_bytes(frozen(result))
    return result


if __name__ == "__main__":
    if len(sys.argv) == 1:
        result = analyze(
            json.loads(gzip.decompress((HERE / "proof.json.gz").read_bytes()))
        )
        need(
            (HERE / "results.json").read_bytes() == frozen(result), "published results"
        )
    else:
        result = trial(*(Path(p).resolve() for p in sys.argv[1:]))
    for key, row in result["rows"].items():
        print(
            key,
            row["original"]["states"],
            row["projected"]["states"],
            len(row["original"]["answers"]),
            row["changed"],
        )
