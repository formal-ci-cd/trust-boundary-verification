"""A finite pre-declared utility policy; no repository intent is inferred."""

import hashlib
import json
from itertools import product

SUCCESS = "github.event.workflow_run.conclusion == 'success'"
PUSH = "github.event.workflow_run.event == 'push'"
MAIN = "github.event.workflow_run.head_branch == 'main'"
GATES = {
    "open": "true",
    "success": SUCCESS,
    "main": MAIN + " && " + SUCCESS,
    "push": PUSH + " && " + SUCCESS,
    "disabled": "false",
    "readonly": SUCCESS,
}
ORIGINS = ["external", "local", "push"]
BRANCHES = ["main", "topic"]


def encode(blob):
    return (json.dumps(blob, sort_keys=True, indent=2) + "\n").encode()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def require(ok, label):
    if not ok:
        raise ValueError(label)


def expected(origin, branch, success, gate):
    denied = origin == "external"
    required = success and not denied
    received = {
        "open": True,
        "success": success,
        "main": success and branch == "main",
        "push": success and origin == "push",
        "disabled": False,
        "readonly": success,
    }[gate]
    return {
        "required": required,
        "report": True,
        "receive": received,
        "denied": received and denied,
        "privileged": received and denied and gate != "readonly",
        "external_any": denied,
        "saved": denied,
        "missed": required and not received,
        "extra": received and not required,
    }


def scenario(origin, branch, success, gate):
    event = "push" if origin == "push" else "pull_request"
    source = f"""name: Build
on: [pull_request, push]
permissions: {{contents: read}}
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo note > note.txt
      - id: publish
        uses: actions/upload-artifact@v4
        with:
          name: log
          path: note.txt
      - if: {str(not success).lower()}
        run: exit 1
"""

    def job(label, condition, write):
        return f"""  {label}:
    runs-on: ubuntu-latest
    if: {condition}
    permissions: {{actions: read, contents: {"write" if write else "read"}}}
    steps:
      - id: take
        uses: actions/download-artifact@v4
        with:
          name: log
          path: {label}
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
"""

    reader = (
        """name: Collect
on:
  workflow_run:
    workflows: [Build]
    types: [completed]
jobs:
"""
        + job("report", "true", False)
        + job("review", GATES[gate], gate != "readonly")
    )
    cfg = {
        "cache_inventory_complete": True,
        "repository_visibility": "public",
        "send_write_tokens": False,
        "operation_outcome": True,
        "disable_cancel_input": True,
        "require_artifact_selection": True,
        "trace_run_pair": [0, 1],
        "trace_pr_placement": "outcomes",
        "denied_artifact_route": {
            "from_job": "build",
            "from_step": "publish",
            "to_job": "review",
            "to_step": "take",
            "name": "log",
        },
        "runs": [
            {
                "run": "run0",
                "event": event,
                "fork": origin == "external",
                "head_branch": branch,
                "base_branch": branch if event == "push" else "main",
                "default_branch": "main",
                "runner_os": "Linux",
            },
            {
                "run": "run1",
                "event": "workflow_run",
                "head_branch": branch,
                "base_branch": "main",
                "default_branch": "main",
                "runner_os": "Linux",
                "workflow_present": True,
            },
        ],
    }
    return {
        "build.yml": source.encode(),
        "collect.yml": reader.encode(),
        "settings.json": encode(cfg),
    }


def plan():
    d = {}
    for origin, branch, ok, g in product(ORIGINS, BRANCHES, (False, True), GATES):
        args = (origin, branch, ok, g)
        d[f"{origin}-{branch}-{int(ok)}-{g}"] = {
            "args": args,
            "sha": {n: sha(y) for n, y in scenario(*args).items()},
            "expected": expected(*args),
        }
    return d


def frontier(disclose_external):
    def obs(origin, branch, ok):
        return (
            origin if disclose_external else ("push" if origin == "push" else "pr"),
            branch,
            ok,
        )

    cases = list(product(ORIGINS, BRANCHES, (False, True)))
    signals = sorted({obs(*x) for x in cases})
    points = set()
    for row in product((False, True), repeat=len(signals)):
        table = dict(zip(signals, row, strict=True))
        actual = [table[obs(*x)] for x in cases]
        forbidden = sum(
            a and o == "external" for a, (o, _, _) in zip(actual, cases, strict=True)
        )
        extra = sum(
            a and (not ok or o == "external")
            for a, (o, _, ok) in zip(actual, cases, strict=True)
        )
        missed = sum(
            not a and ok and o != "external"
            for a, (o, _, ok) in zip(actual, cases, strict=True)
        )
        points.add((forbidden, extra, missed))
    return {
        "observations": len(signals),
        "predicates": 2 ** len(signals),
        "min_extra_plus_missed": min(x + y for _, x, y in points),
        "min_missed_if_no_denied": min(y for f, _, y in points if f == 0),
        "frontier": sorted(
            [
                x
                for x in points
                if not any(
                    all(a <= b for a, b in zip(t, x, strict=True)) and x != t
                    for t in points
                )
            ]
        ),
    }


if __name__ == "__main__":
    print(sha(encode(plan())), frontier(False), frontier(True))
