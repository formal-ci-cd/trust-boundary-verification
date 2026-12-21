"""No interpretation or execution of YAML. Reference labels precede all solver runs."""

import json
import sys
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v165"))
from panel import NAMES, dump, need, sha

ALLOW = {
    "implicit": {"success"},
    "success": {"success"},
    "always": {"success", "failure", "skipped"},
    "failure": {"failure"},
    "notcancelled": {"success", "failure", "skipped"},
}


def oracle(done, gate, rule, expected, permission):
    with TemporaryDirectory() as root:
        p = Path(root)
        name = "card.txt"
        (p / name).write_bytes(b"card\n")
        with ZipFile(p / "parcel.zip", "x") as f:
            f.write(p / name, name)
        if done == expected and gate in ALLOW[rule]:
            with ZipFile(p / "parcel.zip") as f:
                need(f.namelist() == [name], "archive")
                (p / "inbox").mkdir()
                (p / "inbox" / name).write_bytes(f.read(name))
        receive = (p / "inbox" / name).is_file()
        if receive:
            need((p / "inbox" / name).read_bytes() == b"card\n", "content")
        return {
            "start": True,
            "save": True,
            "p2": receive,
            "write": receive and permission == "write",
            "path_receive_send": receive,
        }


def document(done, gate, rule, expected, permission):
    finish = {"success": "echo done", "failure": "exit 1"}
    guard = {
        "implicit": "",
        "success": "success() && ",
        "failure": "failure() && ",
        "always": "always() && ",
        "notcancelled": "!cancelled() && ",
    }[rule]
    test = guard + "github.event.workflow_run.conclusion == '" + expected + "'"
    source = f"""name: Sender
on: pull_request
permissions: {{contents: read}}
jobs:
  send:
    runs-on: ubuntu-latest
    steps:
      - run: echo card > card.txt
      - uses: actions/upload-artifact@v4
        with:
          name: parcel
          path: card.txt
      - run: {finish[done]}
"""
    reader = f"""name: Receiver
on:
  workflow_run:
    workflows: [Sender]
    types: [completed]
permissions: {{contents: read}}
jobs:
  gate:
    if: {str(gate != "skipped").lower()}
    runs-on: ubuntu-latest
    steps:
      - run: {finish.get(gate, "echo done")}
  receive:
    needs: gate
    if: "{test}"
    permissions: {{actions: read, contents: {permission}}}
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: parcel
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
          path: inbox
"""
    cfg = {
        "repository_visibility": "public",
        "send_write_tokens": False,
        "cache_inventory_complete": True,
        "operation_outcome": True,
        "trace_write_scopes": ["contents"],
        "runs": [
            {
                "run": "run0",
                "event": "pull_request",
                "fork": True,
                "default_branch": "main",
                "base_branch": "main",
                "runner_os": "Linux",
            },
            {
                "run": "run1",
                "event": "workflow_run",
                "workflow_present": True,
                "default_branch": "main",
                "base_branch": "main",
                "runner_os": "Linux",
            },
        ],
    }
    return [x.encode() for x in [source, reader, json.dumps(cfg, sort_keys=True)]]


def specs():
    ends = ["success", "failure"]
    return list(product(ends, [*ends, "skipped"], ALLOW, ends, ["read", "write"]))


def freeze(d):
    idx = {}
    for i, spec in enumerate(specs()):
        k = f"g{i:03d}"
        unit = d / "inputs" / k
        unit.mkdir(parents=True)
        body = document(*spec)
        for name, f in zip(NAMES, body, strict=True):
            (unit / name).write_bytes(f)
        idx[k] = dict(
            zip(["source", "reader", "scenario"], map(sha, body), strict=True),
            question="external_pr",
            no_cancel=True,
            parameters=spec,
            expected=oracle(*spec),
        )
    need(
        len(idx) == len({(x["source"], x["reader"]) for x in idx.values()}) == 120,
        "distinct",
    )
    dump(d / "index.json", idx)
    print(
        sha((d / "index.json").read_bytes()),
        sum(r["expected"]["p2"] for r in idx.values()),
    )


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))
