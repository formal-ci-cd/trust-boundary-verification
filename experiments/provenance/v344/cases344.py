"""Preserve syntactic controls. An unsupported action is never a negative observation."""

import json
from copy import deepcopy
from hashlib import sha256


def encode(v):
    return (json.dumps(v, sort_keys=True, indent=2) + "\n").encode()


def sha(v):
    return sha256(v).hexdigest()


def cases():
    ctx = {
        "base_branch": "main",
        "default_branch": "main",
        "head_branch": "fork",
        "runner_os": "Linux",
    }
    cfg = {
        "runs": [
            {**ctx, "run": "run0", "event": "pull_request", "fork": True},
            {**ctx, "run": "run1", "event": "workflow_run", "workflow_present": True},
        ],
        "trace_pr_placement": "boundary",
        "operation_outcome": True,
        "disable_cancel_input": True,
        "trace_run_pair": [0, 1],
        "require_artifact_selection": True,
        "cache_inventory_complete": True,
        "repository_visibility": "private",
        "repository_default_write": False,
        "send_write_tokens": False,
        "trace_write_scopes": ["contents"],
    }
    take = {
        "uses": "actions/download-artifact@v4",
        "with": {
            "name": "report",
            "path": "inbox",
            "github-token": "${{ github.token }}",
            "run-id": "${{ github.event.workflow_run.id }}",
        },
    }
    reader = {
        "name": "Read",
        "on": {"workflow_run": {"workflows": ["Notes"], "types": ["completed"]}},
        "jobs": {
            "read": {
                "runs-on": "ubuntu-latest",
                "permissions": {"actions": "read", "contents": "write"},
                "steps": [take],
            }
        },
    }

    def upload(name):
        return {
            "id": name,
            "uses": "actions/upload-artifact@v4",
            "with": {"name": "report", "path": name + ".txt"},
        }

    a, b = upload("first"), upload("second")
    bg = {**a, "background": True}
    side = {"id": "other", "run": "echo ok", "background": True}
    cases = {
        "plain": [a, b],
        "off": [{**a, "background": False}, b],
        "words": [{"run": "echo background wait wait-all parallel cancel"}, a, b],
        "fields": [
            {**a, "name": "parallel", "env": {"wait": "yes", "cancel": "no"}},
            b,
        ],
        "background": [bg, b],
        "after": [bg, b, {"wait": "first"}],
        "before": [bg, {"wait": "first"}, b],
        "all": [bg, b, {"wait-all": None}],
        "cancel": [bg, {"cancel": "first"}, b],
        "two": [bg, {**b, "background": True}, {"wait": ["first", "second"]}],
        "two-reverse": [{**b, "background": True}, bg, {"wait-all": None}],
        "parallel": [{"parallel": [a, b]}],
        "parallel-run": [
            {"parallel": [{"run": "echo one"}, {"run": "echo two"}]},
            a,
            b,
        ],
        "side": [side, a, b, {"wait-all": None}],
        "dynamic": [
            {**a, "background": "${{ github.event_name == 'pull_request' }}"},
            b,
        ],
        "composite": [{"id": "first", "uses": "lab/note@v1", "background": True}, b],
        "sync-composite": [{"id": "first", "uses": "lab/note@v1"}, b],
        "bare-composite": [{"uses": "lab/note@v1"}, b],
        "async-bare-composite": [{"uses": "lab/note@v1", "background": True}, b],
        "read": [a, b],
    }
    for k, arr in cases.items():
        src = {
            "name": "Notes",
            "on": "pull_request",
            "permissions": {"contents": "read"},
            "jobs": {
                "build": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"run": "echo A > first.txt"},
                        {"run": "echo B > second.txt"},
                        *arr,
                    ],
                }
            },
        }
        dst = deepcopy(reader)
        if k == "read":
            dst["jobs"]["read"]["steps"][0]["background"] = True
        files = {
            "source.yml": encode(src),
            "reader.yml": encode(dst),
            "settings.json": encode(cfg),
        }
        if k.endswith("composite"):
            inner = upload("first")
            del inner["id"]
            code = encode(
                {"name": "memo", "runs": {"using": "composite", "steps": [inner]}}
            )
            files.update(
                {
                    "note.yml": code,
                    "actions.json": encode(
                        {"lab/note@v1": {"path": "note.yml", "sha256": sha(code)}}
                    ),
                }
            )
        yield (
            k,
            files,
            k
            in {"plain", "off", "words", "fields", "sync-composite", "bare-composite"},
        )


def registry():
    return {
        k: {"hashes": {n: sha(v) for n, v in y.items()}, "sequential": sequential}
        for k, y, sequential in cases()
    }


if __name__ == "__main__":
    print(sha(encode(registry())), len(registry()))
