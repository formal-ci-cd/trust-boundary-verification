"""Two upstreams with identical job, step and Artifact names; one fixed reader."""

import hashlib
import json
from itertools import product


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sample(alpha, beta, gate, binding, selected, fork, reverse):
    names = ["Alpha", "Beta"]
    modes = [alpha, beta]
    order = [1, 0] if reverse else [0, 1]
    files = {}
    runs = []
    for i, j in enumerate(order):
        state = modes[j]
        files[f"source{i}.yml"] = f"""name: {names[j]}
on: pull_request
permissions: {{contents: read}}
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo {names[j]} > item.txt
      - id: publish
        if: {str(state != "empty").lower()}
        uses: actions/upload-artifact@v4
        with:
          name: parcel
          path: item.txt
      - if: {str(state == "failed").lower()}
        run: exit 1
""".encode()
        runs.append(
            {
                "run": f"run{i}",
                "event": "pull_request",
                "fork": fork if j == selected else True,
                "head_branch": "shared" if binding == "either" else names[j],
                "base_branch": "main",
                "default_branch": "main",
                "runner_os": "Linux",
            }
        )
    condition = (
        "true" if gate == "all" else f"github.event.workflow_run.conclusion == '{gate}'"
    )
    files["reader.yml"] = f"""name: Consumer
on:
  workflow_run:
    workflows: [Alpha, Beta]
    types: [completed]
permissions: {{actions: read, contents: write}}
jobs:
  receive:
    runs-on: ubuntu-latest
    if: {condition}
    steps:
      - id: inspect
        uses: actions/download-artifact@v4
        with:
          name: parcel
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
""".encode()
    runs.append(
        {
            "run": "run2",
            "event": "workflow_run",
            "workflow_present": True,
            "head_branch": "shared" if binding == "either" else binding,
            "default_branch": "main",
            "runner_os": "Linux",
        }
    )
    cfg = {
        "runs": runs,
        "operation_outcome": True,
        "cache_inventory_complete": True,
        "disable_cancel_input": True,
        "require_artifact_selection": True,
        "repository_visibility": "public",
        "send_write_tokens": False,
        "trace_run_pair": [order.index(selected), 2],
        "trace_pr_placement": "outcomes",
        "denied_artifact_route": {
            "from_job": "build",
            "from_step": "publish",
            "to_job": "receive",
            "to_step": "inspect",
            "name": "parcel",
        },
    }
    files["settings.json"] = encode(cfg)
    return files


def truth(alpha, beta, gate, binding, selected, fork, reverse):
    modes = [alpha, beta]
    choices = [0, 1] if binding == "either" else [["Alpha", "Beta"].index(binding)]

    def receives(index):
        state = modes[index]
        return state != "empty" and gate in (
            "all",
            "failure" if state == "failed" else "success",
        )

    saved = fork and modes[selected] != "empty"
    p = [j == selected and fork and receives(j) for j in choices]
    yes = any(p)
    no = saved and not all(p)
    return {
        "context": fork,
        "saved": saved,
        "restore": yes,
        "write": yes,
        "no": no,
        "d_no": no,
        "fork": False,
        "d_fork": False,
        "any": any(receives(i) for i in choices),
        "selected": selected in choices,
        "other": (1 - selected) in choices,
        "wrong": False,
        "opposite_delivered": 1 - selected in choices and receives(1 - selected),
    }


def plan():
    states = ["ok", "failed", "empty"]
    rows = {}
    for i, args in enumerate(
        product(
            states,
            states,
            ["all", "success", "failure"],
            ["either", "Alpha", "Beta"],
            [0, 1],
            [True, False],
            [False, True],
        )
    ):
        files = sample(*args)
        rows[f"M{i:03}"] = {
            "args": args,
            "sha": {k: sha(v) for k, v in files.items()},
            "expected": truth(*args),
        }
    require(len(rows) == 648, "size")
    return rows


if __name__ == "__main__":
    d = plan()
    t = [r["expected"] for r in d.values()]
    print(
        sha(encode(d)),
        {n: sum(r[n] for r in t) for n in t[0]},
        sum(r["restore"] and r["no"] for r in t),
    )
