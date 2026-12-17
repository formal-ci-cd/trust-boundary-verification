"""Closed synthetic cases. Freeze expected observations before translating YAML."""

import argparse
import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v16"))
from checker16 import solve
from scan import digest, require, write

PROPS = (
    "explicit_shared_read",
    "explicit_member_read",
    "explicit_member_privileged_untrusted_read",
    "opaque_shared_read",
    "opaque_shared_not_read",
    "opaque_member_read",
    "opaque_member_not_read",
    "opaque_member_privileged_untrusted_read",
)


def oracle(tech, untrusted, write_ok, skip_restore, replace, action, disable):
    # Test only one consumer. Its directory remains after a child is overwritten.
    received = not skip_restore
    kept = received and not replace
    explicit = action == "cat" and kept
    possible = action == "make" and received
    choice = possible and not disable
    result = {
        "initial": True,
        "receipt": received,
        "explicit_shared_read": explicit,
        "explicit_member_read": explicit,
        "explicit_member_privileged_untrusted_read": explicit
        and untrusted
        and write_ok,
        "opaque_shared_read": choice,
        "opaque_shared_not_read": possible,
        "opaque_member_read": choice and kept,
        "opaque_member_not_read": possible and kept,
        "opaque_member_privileged_untrusted_read": choice
        and kept
        and untrusted
        and write_ok,
        "same_step_both": False,
        "chain": (explicit or (choice and kept)) and untrusted and write_ok,
    }
    if tech == "artifact":
        result["saved"] = True
    return {k: "reach" if v else "unreachable" for k, v in result.items()}


def make(d, tech, untrusted, write_ok, skip_restore, replace, action, disable):
    d.mkdir()
    config = {
        "operation_outcome": True,
        "trace_lineage": "object_0:item.txt",
        "assume_upload_input": True,
        "no_opaque_reads": disable,
        "track_received_paths": True,
    }
    receiver = ""
    if tech == "artifact":
        event = "pull_request" if untrusted else "push"
        (d / "source.yml").write_text(f"""name: Local
on: {event}
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo sample > item.txt
      - uses: actions/upload-artifact@v4
        with: {{name: item, path: item.txt}}
""")
        config.update(
            send_write_tokens=False,
            runs=[
                {"run": "run0", "event": event, "fork": untrusted},
                {"run": "run1", "workflow_present": True},
            ],
            upload_file_roots=[{"job": 0, "step": 1, "path": "/workspace/item.txt"}],
        )
        receiver = """on:
  workflow_run:
    workflows: [Local]
    types: [completed]
"""
        restore = """uses: actions/download-artifact@v4
        with:
          name: item
          path: store
          run-id: ${{ github.event.workflow_run.id }}
          github-token: ${{ github.token }}"""
    else:
        receiver = "on: push\n"
        config.update(
            runs=[
                {
                    "run": "run0",
                    "event": "push",
                    "base_branch": "main",
                    "default_branch": "main",
                }
            ],
            cache_inventory_complete=True,
            cache_inventory=[
                {
                    "id": "stock",
                    "key": "k",
                    "version": "v1",
                    "created_order": 1,
                    "scope": {"branch": "main"},
                    "path": "/workspace/store",
                    "untrusted": untrusted,
                    "members": [
                        {"relative_path": "item.txt", "contents": ["sample\n"]}
                    ],
                }
            ],
        )
        restore = """uses: actions/cache/restore@v4
        with: {key: k, path: store, version: v1}"""
    receiver += f"""permissions:
  contents: {"write" if write_ok else "read"}
  actions: read
jobs:
  consume:
    runs-on: ubuntu-latest
    steps:
      - """
    receiver += ("if: false\n        " if skip_restore else "") + restore + "\n"
    if replace:
        receiver += "      - run: echo sample > store/item.txt\n"
    receiver += (
        "      - "
        + {
            "cat": "run: cat store/item.txt",
            "make": "run: make",
            "skip": "if: false\n        run: make",
            "none": "run: echo done",
        }[action]
        + "\n"
    )
    (d / "consumer.yml").write_text(receiver)
    write(d / "scenario.json", config)
    return {p.name: digest(p) for p in d.iterdir()}


def design(root):
    root.mkdir()
    cases = {}
    for row in product(
        ["artifact", "cache"],
        *([[False, True]] * 4),
        ["cat", "make", "skip", "none"],
        [False, True],
    ):
        key = "-".join(str(int(x)) if isinstance(x, bool) else x for x in row)
        cases[key] = {"files": make(root / key, *row), "expected": oracle(*row)}
        if row[-1]:
            other = cases[key[:-1] + "0"]["files"]
            require(
                all(
                    other[f] == v
                    for f, v in cases[key]["files"].items()
                    if f.endswith(".yml")
                ),
                key,
            )
    write(root / "design.json", cases)
    print(len(cases), digest(root / "design.json"))


def one(args, key, case):
    work = args.output / key
    work.mkdir()
    src = args.root / key
    require({p.name: digest(p) for p in src.iterdir()} == case["files"], key)
    inputs = [f for f in ("source.yml", "consumer.yml") if f in case["files"]]
    cmd = [
        args.binary.resolve(),
        "compile",
        *inputs,
        "--scenario",
        "scenario.json",
        "--output",
        (work / "model.smv").resolve(),
    ]
    if args.per_path:
        cmd.append("--per-path-opaque-reads")
    with (work / "compile.log").open("xb") as log:
        subprocess.run(cmd, cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
    m = json.loads((work / "model.smv.map.json").read_bytes())
    [receipt] = m["member_receipts"]
    study = m["received_reads"]
    require(("path_choices" in m["opaque_reads"]) == args.per_path, key)
    require(
        study["expanded"]
        and not study["missing"]
        and receipt["relative_path"] == "item.txt",
        key,
    )
    terms = {
        "initial": "TRUE",
        "receipt": receipt["received"],
        **{k: "received_" + k for k in PROPS},
    }
    terms["same_step_both"] = (
        "(received_opaque_member_read & received_opaque_member_not_read)"
    )
    terms["chain"] = (
        "("
        + receipt["untrusted"]
        + " & (received_explicit_member_privileged_untrusted_read | received_opaque_member_privileged_untrusted_read))"
    )
    if key.startswith("artifact"):
        terms["saved"] = "object_0"
    require(set(terms) == case["expected"].keys(), key)
    record = {
        "key": key,
        "added": len(study["added"]),
        "mapping": digest(work / "model.smv.map.json"),
        "model": digest(work / "model.smv"),
    }
    for method in ("bdd", "sat"):
        dest = work / method
        dest.mkdir()
        params = SimpleNamespace(timeout=60, method=method, bound=32)
        record[method] = solve(params, key, work, dest, terms)["answers"]
    return record


def run(args):
    plan = args.root / "design.json"
    require(digest(plan) == args.pin, "design drift")
    cases = json.loads(plan.read_bytes())
    require(len(cases) == 256, "denominator")
    args.output.mkdir()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda k: one(args, k, cases[k]), cases))
    write(args.output / "records.json", rows)
    report = {
        "pin": args.pin,
        "inputs": len(rows),
        "added": sum(r["added"] for r in rows),
    }
    for method in ("bdd", "sat"):
        diff = []
        count = Counter()
        for r in rows:
            for k, v in cases[r["key"]]["expected"].items():
                ans = r[method][k]
                count[ans] += 1
                if ans != v:
                    diff.append([r["key"], k, v, ans])
        report[method] = {"counts": count, "differences": diff}
        print(method, count, len(diff), diff[:4])
    write(args.output / "summary.json", report)
    require(
        not any(report[k]["differences"] for k in ("bdd", "sat")),
        "unresolved differences",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--pin")
    p.add_argument("--per-path", action="store_true")
    p.add_argument("--binary", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()
    if a.pin:
        run(a)
    else:
        design(a.root)
