"""Typed frontend for literal pairs. Does not read the Rust IR, file paths, labels or answers."""

import json
import re
from itertools import product

UP = "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02"
DOWN = "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093"
HEAD = "github.event.workflow_run."
REPO = HEAD + "head_repository.full_name"
SHA = HEAD + "head_sha"


def need(cond, why):
    if not cond:
        raise ValueError(why)


def unique(items):
    data = dict(items)
    need(len(data) == len(items), "duplicate JSON key")
    return data


def keys(d, req, opt=""):
    need(
        type(d) is dict
        and set(req.split()) <= d.keys() <= set((req + " " + opt).split()),
        "unsupported keys",
    )


def literal(s, pattern=r"[A-Za-z][A-Za-z0-9_-]*"):
    need(type(s) is str and re.fullmatch(pattern, s), "literal syntax")
    return s


def boolean(b):
    need(type(b) is bool, "boolean expected")
    return b


def scenario(raw):
    s = json.loads(raw, object_pairs_hook=unique)
    fixed = {
        "operation_outcome": True,
        "disable_cancel_input": True,
        "cache_inventory_complete": True,
        "repository_default_write": False,
        "require_artifact_selection": True,
        "trace_write_scopes": ["contents"],
        "split_artifact_overwrite": True,
        "trace_pr_placement": "boundary",
        "trace_run_pair": [0, 1],
    }
    keys(
        s,
        " ".join(fixed)
        + " runs repository_visibility send_write_tokens assume_overwrite_delete",
        "classify_receipts classify_completions require_successful_ancestors github_repository",
    )
    need(
        all(json.dumps(s[k]) == json.dumps(v) for k, v in fixed.items()),
        "unsupported semantics",
    )
    for k in (
        "classify_receipts",
        "classify_completions",
        "require_successful_ancestors",
    ):
        need(s.get(k, False) is False, "extra semantics")
    need(s["repository_visibility"] in ("public", "private"), "visibility")
    boolean(s["assume_overwrite_delete"])
    need(
        not boolean(s["send_write_tokens"]) or s["repository_visibility"] == "private",
        "write grant",
    )
    need(type(s["runs"]) is list and len(s["runs"]) == 2, "two runs")
    a, b = s["runs"]
    for i, z in enumerate([a, b]):
        keys(
            z,
            "run event head_branch base_branch default_branch runner_os "
            + ("fork" if not i else "workflow_present"),
            "github_head_sha github_head_repository" if not i else "",
        )
        need(
            z["run"] == "run" + str(i)
            and z["event"] == ("pull_request", "workflow_run")[i]
            and z["runner_os"] == "Linux"
            and z["base_branch"] == z["default_branch"] == "main"
            and z["head_branch"] in ("feature", "sample"),
            "run context",
        )
    need(b["workflow_present"] is True, "workflow absent")
    boolean(a["fork"])
    for d, k in ((a, "github_head_repository"), (s, "github_repository")):
        if k in d:
            literal(d[k], r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
    if "github_head_sha" in a:
        literal(a["github_head_sha"], "[a-f0-9]{40}")
    if "github_head_repository" in a and "github_repository" in s:
        need(
            (a["github_head_repository"].lower() != s["github_repository"].lower())
            == a["fork"],
            "inconsistent origin",
        )
    return s


def guards(g, s):
    # Freeze an unknown event comparison for the whole execution, not afresh at each step.
    parts = [] if g is True else g.split(" && ") if type(g) is str else [None]
    a = s["runs"][0]
    accepted = [True, True]
    symbols = []
    for part in parts:
        if part == HEAD + "event == 'pull_request'":
            continue
        if part in [HEAD + "conclusion == '" + x + "'" for x in ("success", "failure")]:
            accepted[int(part.endswith("'success'"))] = False
        elif part in (REPO + " == github.repository", REPO + " != github.repository"):
            if (" != " in part) != a["fork"]:
                accepted = [False, False]
        elif part and (
            m := re.fullmatch(
                r"(github\.event\.workflow_run\.(?:head_repository\.full_name|head_sha)) == '([A-Za-z0-9_./-]+)'",
                part,
            )
        ):
            ref, val = m.groups()
            key = "github_head_sha" if ref == SHA else "github_head_repository"
            if key in a:
                if a[key].lower() != val.lower():
                    accepted = [False, False]
            else:
                need(ref not in [r for r, _ in symbols], "dependent unknowns")
                symbols.append((ref, val))
        else:
            raise ValueError("unsupported condition")
    for bits in product((False, True), repeat=len(symbols)):
        yield (
            [x and all(bits) for x in accepted],
            [(r, v, b) for (r, v), b in zip(symbols, bits, strict=True)],
        )


def command(x, receiver, site):
    keys(x, "", "name uses run with if continue-on-error")
    if "name" in x:
        literal(x["name"], "[a-zA-Z0-9 _-]+")
    cond = x.get("if", True)
    need(type(cond) is bool or cond == "always()", "step guard")
    cmd = {
        "kind": "noop",
        "path": "",
        "name": "",
        "value": "",
        "site": site,
        "skip": cond is False,
        "always": cond == "always()",
        "replace": False,
        "tolerate": boolean(x.get("continue-on-error", False)),
        "required": False,
    }
    if "run" in x:
        need(set(x) <= {"name", "run"}, "shell options")
        code = x["run"]
        if receiver:
            if code != "echo NOTE-S":
                cmd.update(
                    kind="read",
                    path=literal(
                        code, r"cat [A-Za-z][A-Za-z0-9_-]*/[A-Za-z][A-Za-z0-9_-]*\.txt"
                    )[4:],
                )
        else:
            literal(code, r"echo [A-Za-z][A-Za-z0-9_-]* > [A-Za-z][A-Za-z0-9_-]*\.txt")
            cmd.update(kind="write", path=code.split()[3], value=code.split()[1] + "\n")
        return cmd
    need(x.get("uses") == (DOWN if receiver else UP), "unreviewed action")
    w = x.get("with")
    if receiver:
        keys(w, "name path github-token run-id")
        need(
            w["github-token"] == "${{ github.token }}"
            and w["run-id"] == "${{ github.event.workflow_run.id }}",
            "different source",
        )
        cmd.update(kind="fetch", path=literal(w["path"]))
    else:
        keys(w, "name path", "overwrite if-no-files-found retention-days")
        need(
            w.get("retention-days", "1") == "1"
            and w.get("if-no-files-found", "warn") in ("warn", "ignore", "error"),
            "save settings",
        )
        cmd.update(
            kind="save",
            path=literal(w["path"], r"[A-Za-z][A-Za-z0-9_-]*\.txt"),
            replace=boolean(w.get("overwrite", False)),
            required=w.get("if-no-files-found") == "error",
        )
    cmd["name"] = literal(w["name"])
    return cmd


def decode(pair, raw):
    need(type(pair) is list and len(pair) == 2, "bad YAML syntax")
    src, dst = pair
    s = scenario(raw)
    fork = s["runs"][0]["fork"]
    for w in pair:
        keys(w, "name on jobs", "permissions")
        literal(w["name"], "[a-zA-Z0-9 _-]+")
        need(type(w["jobs"]) is dict and w["jobs"], "job required")
        if "permissions" in w:
            keys(w["permissions"], "contents")
            need(
                w["permissions"]["contents"] in ("read", "write"),
                "workflow permissions",
            )
    need(
        src["on"] == "pull_request"
        and dst["on"]
        == {"workflow_run": {"workflows": [src["name"]], "types": ["completed"]}}
        and len(dst["jobs"]) == 1,
        "event pair",
    )
    jobs = []
    writers = []
    gets = 0
    for w, receiver in ((src, False), (dst, True)):
        for ident, job in w["jobs"].items():
            literal(ident)
            keys(
                job,
                "runs-on steps" + (" if" if receiver else ""),
                "permissions timeout-minutes",
            )
            need(
                job["runs-on"] == "ubuntu-latest"
                and job.get("timeout-minutes", "3") == "3",
                "runner",
            )
            rights = job.get("permissions", w.get("permissions"))
            keys(rights, "contents actions" if receiver else "contents")
            need(rights["contents"] in ("read", "write"), "rights")
            write = rights["contents"] == "write"
            if receiver:
                need(rights["actions"] in ("read", "none"), "actions permissions")
                fetch = rights["actions"] == "read"
                gate = job["if"]
            steps = []
            need(type(job["steps"]) is list and job["steps"], "steps")
            for x in job["steps"]:
                op = command(x, receiver, gets if receiver else len(writers))
                if op["kind"] == "fetch":
                    gets += 1
                if op["kind"] == "save":
                    writers.append(write and (not fork or s["send_write_tokens"]))
                steps.append(op)
            jobs.append(steps)
    need(writers and gets, "no transfer sites")
    return [
        (
            {
                "jobs": jobs,
                "senderWrite": writers,
                "externalPR": fork,
                "receiverWrite": write,
                "fetchAllowed": fetch,
                "onSuccess": [ok],
                "onFailure": [bad],
                "forceDelete": s["assume_overwrite_delete"],
            },
            bits,
        )
        for (ok, bad), bits in guards(gate, s)
    ]
