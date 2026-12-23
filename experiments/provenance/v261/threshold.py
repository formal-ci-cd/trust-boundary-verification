"""Finite prediction for a distinguished ordinary producer and a success-only reader."""

import hashlib
import json
from itertools import product


def require(ok, why):
    if not ok:
        raise ValueError(why)


def encode(v):
    return (json.dumps(v, sort_keys=True, indent=2) + "\n").encode()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def prediction(n, k, split):
    require(n >= 1 and k >= 0, "counts")
    possible = (n <= k + 1) if split else (n == 1)
    branch = (k >= n) if split else (n == 1 and k >= 1)
    return {
        "saved": True,
        "restore": possible,
        "write": possible,
        "c": True,
        "c_yes": possible,
        "c_no": n + k >= 2,
        "c_branch": branch,
        "c_stuck": False,
        "d": True,
        "d_yes": possible,
        "d_no": n >= 2,
        "d_branch": False,
        "d_stuck": False,
    }


def files(n, k, split):
    src = "name: Build\non: pull_request\npermissions: {contents: read}\njobs:\n"
    for kind, size in [("n", n), ("k", k)]:
        overwrite = str(kind == "k").lower()
        for i in range(size):
            src += f"""  {kind}{i}:
    runs-on: ubuntu-latest
    steps:
      - run: echo {kind}{i} > note.txt
      - id: publish
        uses: actions/upload-artifact@v4
        continue-on-error: {overwrite}
        with:
          name: parcel
          path: note.txt
          overwrite: {overwrite}
"""
    reader = """name: Read
on:
  workflow_run:
    workflows: [Build]
    types: [completed]
permissions: {actions: read, contents: write}
jobs:
  report:
    runs-on: ubuntu-latest
    if: github.event.workflow_run.conclusion == 'success'
    steps:
      - id: inspect
        uses: actions/download-artifact@v4
        with:
          name: parcel
          path: inbox
          github-token: ${{ github.token }}
          run-id: ${{ github.event.workflow_run.id }}
"""
    runs = [
        {
            "run": f"run{i}",
            "event": event,
            "base_branch": "main",
            "default_branch": "main",
            "head_branch": "topic",
            "runner_os": "Linux",
        }
        for i, event in enumerate(["pull_request", "workflow_run"])
    ]
    runs[0]["fork"] = True
    runs[1]["workflow_present"] = True
    cfg = {
        "runs": runs,
        "operation_outcome": True,
        "require_artifact_selection": True,
        "disable_cancel_input": True,
        "cache_inventory_complete": True,
        "send_write_tokens": False,
        "repository_visibility": "public",
        "trace_run_pair": [0, 1],
        "trace_pr_placement": "outcomes",
        "split_artifact_overwrite": split,
        "denied_artifact_route": {
            "name": "parcel",
            "from_job": "n0",
            "from_step": "publish",
            "to_job": "report",
            "to_step": "inspect",
        },
    }
    return {
        "source.yml": src.encode(),
        "reader.yml": reader.encode(),
        "settings.json": encode(cfg),
    }


def design(limit=10):
    out = {}
    for total in range(1, limit + 1):
        for n, split in product(range(1, total + 1), (False, True)):
            k = total - n
            name = f"{n:02}-{k:02}-" + ("split" if split else "atomic")
            out[name] = {
                "args": [n, k, split],
                "sha": {name: sha(b) for name, b in files(n, k, split).items()},
                "expected": prediction(n, k, split),
            }
    return out


if __name__ == "__main__":
    d = design()
    print(sha(encode(d)), len(d))
    for split in (False, True):
        print(
            split,
            {
                t: sum(r["expected"][t] for r in d.values() if r["args"][-1] == split)
                for t in ["restore", "c_branch", "c_no", "d_no"]
            },
        )
