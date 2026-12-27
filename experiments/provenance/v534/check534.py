"""Offline receiver controls for the implementation described in the rule table."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
UP = "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02"
DOWN = "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093"
CASES = {
    "fork": (0, True, True),
    "same-repo": (0, False, False),
    "read": (0, True, False),
    "absent": (None, False, False),
    "no-actions": (None, False, False),
    "skip": (None, False, False),
    "duplicate": (0, True, True),
    "empty-warn": (0, True, True),
    "empty-ignore": (0, True, True),
    "empty-error": (0, True, True),
    "atomic": (1, True, True),
    "split": (1, True, True),
}


def ensure(ok, details):
    if not ok:
        raise ValueError(details)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fixture(tag):
    cfg = json.loads((ROOT / "examples/receipt-receiver/settings.json").read_bytes())
    cfg["runs"][0]["fork"] = tag != "same-repo"
    cfg["runs"][1]["workflow_present"] = tag != "absent"
    cfg["split_artifact_overwrite"] = tag != "atomic"
    cfg["assume_overwrite_delete"] = True
    cfg["classify_completions"] = cfg["classify_receipts"] = False
    producer = f"""name: Issue
on: pull_request
jobs:
  save:
    runs-on: ubuntu-latest
    permissions: {{contents: read}}
    steps:
      - run: echo first > first.txt
      - uses: {UP}
        with: {{name: notes, path: first.txt}}
"""
    repeated = tag.startswith("empty-") or tag in {"atomic", "split", "duplicate"}
    if repeated:
        path = "missing.txt" if tag.startswith("empty-") else "later.txt"
        mode = tag.removeprefix("empty-") if tag.startswith("empty-") else "warn"
        producer += f"""      - run: echo second > later.txt
      - uses: {UP}
        with:
          name: notes
          path: {path}
          overwrite: {str(tag != "duplicate").lower()}
          if-no-files-found: {mode}
"""
    conclusion = "failure" if tag in ("duplicate", "empty-error") else "success"
    condition = (
        "false"
        if tag == "skip"
        else f"github.event.workflow_run.conclusion == '{conclusion}'"
    )
    consumer = f"""name: Receive
on:
  workflow_run:
    workflows: [Issue]
    types: [completed]
jobs:
  fetch:
    runs-on: ubuntu-latest
    if: {condition}
    permissions: {{actions: {"none" if tag == "no-actions" else "read"}, contents: {"read" if tag == "read" else "write"}}}
    steps:
      - uses: {DOWN}
        with:
          name: notes
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
    return {
        "producer.yml": producer.encode(),
        "consumer.yml": consumer.encode(),
        "settings.json": json.dumps(cfg, sort_keys=True).encode(),
    }


def run_case(root, b, tag):
    d = root / tag
    d.mkdir()
    inputs = fixture(tag)
    for n, v in inputs.items():
        (d / n).write_bytes(v)

    def call(cmd, *args):
        with (
            (d / f"{cmd}.log").open("xb") as out,
            (d / f"{cmd}.stderr").open("xb") as err,
        ):
            subprocess.run(
                [b, cmd, *args], cwd=d, check=True, stdout=out, stderr=err, timeout=75
            )

    call(
        "compile",
        "producer.yml",
        "consumer.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    )
    m = json.loads((d / "pair.smv.map.json").read_bytes())
    raw = (d / "pair.smv").read_bytes()
    q = {
        n: m["properties"][n]
        for n in ("no_pr_artifact_boundary", "no_pr_object_restored")
    }
    for r in m["object_receipts"]:
        ensure(r["job"] == 1 and r["step"] == 0, r)
        q["no_receipt_" + r["object"]] = "AG !" + r["received"]
    core = b"".join(
        line
        for line in raw.splitlines(keepends=True)
        if not line.startswith(b"CTLSPEC NAME ")
    )
    ensure(b"CTLSPEC" not in core, tag)
    probe = core + "".join(f"CTLSPEC NAME {n} := {x};\n" for n, x in q.items()).encode()
    (d / "test.smv").write_bytes(probe)
    (d / "test.smv.map.json").write_text(
        json.dumps(
            {**m, "properties": q, "primary_property": "no_pr_artifact_boundary"}
        )
    )
    call(
        "verify", "test.smv", "--answers-only", "--log", "nusmv.log", "--timeout", "60"
    )
    doc = json.loads((d / "verify.log").read_bytes())
    log = (d / "nusmv.log").read_bytes()
    ensure(
        doc["status"] in ("completed", "completed-with-unknown-coverage")
        and doc["initial_states_nonempty"]
        is doc["ctl_initial_states_nonempty"]
        is doc["answers_only"]
        is True
        and b"No deadlock state exists" in log,
        tag,
    )
    table = {r["expression"]: r["value"] for r in doc["properties"]}
    ensure(
        set(table) == set(q.values())
        and len(q) == len(doc["properties"]) == len(table)
        and all(type(v) is bool for v in table.values()),
        tag,
    )
    return {
        "inputs": {s: digest(v) for s, v in inputs.items()},
        "status": doc["status"],
        "properties": table,
        "model": digest(raw),
        "probe": digest(probe),
        "solver": digest(log),
        "diagnostics": [r["code"] for r in m["ir"]["diagnostics"]],
        "reach": {n: not table[x] for n, x in q.items()},
    }


def check(doc):
    ensure(set(doc["cases"]) == set(CASES), "roster")
    catalog = json.loads((ROOT / "assets/action-references.json").read_bytes())[
        "references"
    ]
    for ref in (UP, DOWN):
        ensure(
            catalog[ref]["revision"] == ref.split("@")[1]
            and catalog[ref]["major"] == 4,
            ref,
        )
    for field in ("binary", "solver"):
        ensure(len(bytes.fromhex(doc[field])) == 32, field)
    count = 0
    for n, (generation, fork, gain) in CASES.items():
        row = doc["cases"][n]
        expected = {"no_pr_artifact_boundary": gain, "no_pr_object_restored": fork}
        for i in range(fixture(n)["producer.yml"].count(UP.encode())):
            expected[f"no_receipt_object_{i}"] = i == generation
        ensure(row["inputs"] == {s: digest(v) for s, v in fixture(n).items()}, n)
        ensure(
            row["reach"] == expected
            and all(type(v) is bool for v in row["reach"].values()),
            (n, row["reach"], expected),
        )
        ensure(row["status"] == "completed-with-unknown-coverage", n)
        ensure(
            sorted(row["diagnostics"])
            == sorted(
                ["cache-inventory-closed"]
                + (["artifact-read-permission"] if n == "no-actions" else [])
            ),
            n,
        )
        ensure(
            all(
                len(bytes.fromhex(row[key])) == 32
                for key in ("model", "probe", "solver")
            ),
            n,
        )
        original = {
            "AG !pr_artifact_boundary": not gain,
            "AG !pr_object_restored": not fork,
        }
        for i in range(len(expected) - 2):
            original[f"AG !object_receipt_{i}"] = i != generation
        ensure(
            row["properties"] == original
            and all(type(v) is bool for v in row["properties"].values()),
            n,
        )
        count += len(expected)
    print(len(CASES), "models,", count, "answers")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        first = json.loads((HERE / "measured.json").read_bytes())
        latest = json.loads((HERE / "release.json").read_bytes())
        check(first)
        check(latest)
        paired = json.loads((HERE.parent / "v531/records.json").read_bytes())
        ensure(first["solver"] == latest["solver"] == paired["solver"], "solver")
        ensure(latest["binary"] == paired["compiler"], "compiler")
        for key in CASES:
            # Per-case solver is a log hash. The log contains wall time and a PID.
            a, b = first["cases"][key], latest["cases"][key]
            ensure({**a, "solver": b["solver"]} == b, key)
    else:
        b, root = map(Path, sys.argv[1:])
        b = b.resolve()
        root.mkdir()
        data = {
            "binary": digest(b.read_bytes()),
            "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
            "cases": {n: run_case(root, b, n) for n in CASES},
        }
        (root / "measured.json").write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n"
        )
        check(data)
