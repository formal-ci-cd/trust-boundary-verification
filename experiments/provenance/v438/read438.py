"""Strict recognizer for the synthetic direct-transfer subset."""

import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path


def need(ok, where):
    if not ok:
        raise ValueError(f"unsupported or invalid input: {where}")


def unique(pairs):
    mapping = dict(pairs)
    need(len(mapping) == len(pairs), "duplicate JSON key")
    return mapping


def fields(obj, required, optional=""):
    names = set(required.split())
    need(isinstance(obj, dict) and names <= obj.keys() <= names | set(optional.split()),
         required)


def identifier(value):
    need(isinstance(value, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", value),
         "literal identifier")


def right(value):
    need(value in ("read", "write"), "contents")
    return value == "write"


@lru_cache(maxsize=64)
def yaml(raw):
    result = subprocess.run(
        ["ruby", str(Path(__file__).with_name("read_yaml.rb"))], input=raw,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
    )
    need(result.returncode == 0, result.stderr.decode(errors="replace")[:300])
    return json.loads(result.stdout, object_pairs_hook=unique)


def job_steps(job):
    need(job["runs-on"] == "ubuntu-latest" and isinstance(job["steps"], list)
         and job["steps"], "job")
    return job["steps"]


def file_write(line):
    match = re.fullmatch(r"echo [A-Za-z0-9]+ > ([A-Za-z][A-Za-z0-9_-]*\.txt)", line)
    need(match, "literal echo")
    return match[1]


def sender(doc):
    fields(doc, "name on jobs permissions")
    identifier(doc["name"])
    need(doc["on"] == "pull_request", "source trigger")
    fields(doc["permissions"], "contents")
    writer = right(doc["permissions"]["contents"])
    jobs = doc["jobs"]
    need(isinstance(jobs, dict) and len(jobs) == 1, "one source job")
    (name, job), = jobs.items()
    identifier(name)
    fields(job, "runs-on steps")
    first, *uploads = job_steps(job)
    fields(first, "run")
    need(isinstance(first["run"], str), "preparation")
    files = [file_write(line) for line in first["run"].splitlines()]
    need(len(files) == len(set(files)), "duplicate preparation")
    post = bool(uploads and isinstance(uploads[-1], dict) and "run" in uploads[-1])
    if post:
        last = uploads.pop()
        fields(last, "run")
        need(isinstance(last["run"], str) and file_write(last["run"]) not in files, "post")
    need(len(uploads) == len(files) > 0, "one literal file per upload")
    steps, names = [], set()
    for step, path in zip(uploads, files, strict=True):
        fields(step, "uses with", "if continue-on-error")
        need(step["uses"] == "actions/upload-artifact@v4", "upload")
        w = step["with"]
        fields(w, "name path", "overwrite")
        identifier(w["name"])
        names.add(w["name"])
        need(w["path"] == path, "upload path")
        guard = step.get("if", True)
        overwrite, allow = w.get("overwrite", False), step.get("continue-on-error", False)
        need((type(guard) is bool or guard == "always()") and type(overwrite) is bool
             and type(allow) is bool, "upload controls")
        steps.append((guard, overwrite, allow))
    need(len(names) == 1, "single artifact name")
    return doc["name"], names.pop(), writer, steps, post


def receivers(doc, workflow, artifact):
    fields(doc, "name on jobs")
    identifier(doc["name"])
    need(doc["on"] == {"workflow_run": {"workflows": [workflow], "types": ["completed"]}},
         "workflow_run")
    jobs = doc["jobs"]
    need(isinstance(jobs, dict) and jobs, "receiver jobs")
    enabled = {True: set(), False: set()}
    for name, job in jobs.items():
        identifier(name)
        fields(job, "runs-on if permissions steps")
        perms = job["permissions"]
        fields(perms, "actions contents")
        need(perms["actions"] == "read", "actions")
        writer = right(perms["contents"])
        steps = job_steps(job)
        need(len(steps) == 1, "one download per job")
        fields(steps[0], "uses with")
        need(steps[0]["uses"] == "actions/download-artifact@v4" and steps[0]["with"] == {
            "name": artifact, "path": "inbox", "github-token": "${{ github.token }}",
            "run-id": "${{ github.event.workflow_run.id }}",
        }, "source run and download")
        guard = job["if"]
        if guard is False:
            continue
        conditions = {
            "always()": (True, False),
            "github.event.workflow_run.conclusion == 'success'": (True,),
            "github.event.workflow_run.conclusion == 'failure'": (False,),
        }
        need(isinstance(guard, str) and guard in conditions, "receiver condition")
        for status in conditions[guard]:
            enabled[status].add(writer)
    return enabled


def scenario(raw, writer):
    data = json.loads(raw, object_pairs_hook=unique)
    need(isinstance(data, dict), "scenario")
    absent = object()
    fixed = data.pop("operation_outcome", absent)
    deletion = data.pop("assume_overwrite_delete", None)
    token = data.pop("send_write_tokens", absent)
    need(fixed is True or fixed is absent, "operation")
    need(type(deletion) is bool, "delete")
    need(type(token) is bool or token is absent, "fork")
    baseline = {
        "cache_inventory_complete": True, "classify_completions": True,
        "classify_receipts": True, "disable_cancel_input": True,
        "repository_default_write": False, "repository_visibility": "private",
        "require_artifact_selection": True, "split_artifact_overwrite": True,
        "runs": [
            {"base_branch": "main", "default_branch": "main", "event": "pull_request",
             "fork": True, "head_branch": "feature", "run": "run0", "runner_os": "Linux"},
            {"base_branch": "main", "default_branch": "main", "event": "workflow_run",
             "head_branch": "feature", "run": "run1", "runner_os": "Linux",
             "workflow_present": True},
        ],
        "trace_pr_placement": "boundary", "trace_run_pair": [0, 1],
        "trace_write_scopes": ["contents"],
    }
    need(json.dumps(data, sort_keys=True) == json.dumps(baseline, sort_keys=True),
         "scenario constants")
    tokens = {False, True} if token is absent else {token}
    return fixed is True, deletion, {writer and t for t in tokens}
