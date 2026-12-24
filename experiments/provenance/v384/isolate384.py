"""Isolate dictionary entries on the unchanged workflow and count lexical categories."""

import json
import os
import re
import resource
import subprocess
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

import yaml
from coverage384 import (
    COMPILER,
    SOLVER,
    attempt,
    blobs,
    catalogue,
    check,
    cohort,
    routes,
    step_at,
    verified,
    workflow_files,
)


def expression(value):
    if not isinstance(value, str):
        return "non-scalar"
    if "${{" not in value:
        return "fixed text"
    if re.fullmatch(
        r"\s*\$\{\{\s*inputs\.[a-z_][\w-]*\s*\}\}\s*", value, re.IGNORECASE
    ):
        return "single input"
    if re.search(r"\binputs\s*[.\[]", value, re.IGNORECASE):
        return "input expression"
    return "other expression"


def describe_calls(g, get, name):
    for c in g["edges"]:
        if c["kind"] != "action" or c["ref"] != name:
            continue
        s, _ = step_at(get, g["nodes"], c)
        args = s.get("with", {})
        tags = Counter(["calls"])
        if isinstance(args, dict):
            shapes = Counter(expression(value) for value in args.values())
            for kind, n in shapes.items():
                tags["values " + kind] += n
                tags["has " + kind] += 1
            if not shapes:
                tags["empty"] += 1
            elif set(shapes) == {"fixed text"}:
                tags["only fixed text"] += 1
        else:
            tags["non-mapping"] += 1
        yield tags


def description(doc):
    steps = doc["runs"]["steps"]
    flags = set()
    for step in steps:
        for key in set(step) - {
            "if",
            "name",
            "id",
            "run",
            "shell",
            "uses",
            "env",
            "with",
        }:
            label = {
                "continue-on-error": "tolerance",
                "working-directory": "directory",
                "timeout-minutes": "timeout",
            }.get(key, "other extra")
            flags.add(label)
            if key == "continue-on-error":
                v = step[key]
                flags.add(
                    "fixed boolean" if type(v) is bool else "non-boolean tolerance"
                )
            elif key == "working-directory":
                flags.add("directory " + expression(step[key]))
        for key, value in step.items():
            if key == "with" and isinstance(value, dict):
                fields = [
                    (
                        "artifact name or path"
                        if k in ("name", "path")
                        and step.get("uses", "")
                        .lower()
                        .startswith(
                            ("actions/upload-artifact@", "actions/download-artifact@")
                        )
                        else "other argument",
                        str(v),
                    )
                    for k, v in value.items()
                ]
            else:
                fields = [(key if key in ("run", "if", "env") else "other", str(value))]
            for field, text in fields:
                if re.search(r"\bsteps\.[a-z_][\w-]*\.outputs\b", text, re.IGNORECASE):
                    flags.add("dot output in " + field)
                if re.search(r"\bsteps\s*[.\[]", text, re.IGNORECASE):
                    flags.add("step context in " + field)
                if re.search(r"\binputs\s*[.\[]", text, re.IGNORECASE):
                    flags.add("input context in " + field)
    return flags


def unsupported_step_shape(doc):
    # Distinguish an extra key from the other syntactic alternatives in the same error.
    tags = set()
    for step in doc["runs"]["steps"]:
        if set(step) - {
            "if",
            "name",
            "id",
            "run",
            "shell",
            "uses",
            "env",
            "with",
            "working-directory",
            "continue-on-error",
        }:
            tags.add("another key")
        if (
            ("working-directory" in step and "run" not in step)
            or ("run" in step) == ("uses" in step)
            or ("run" in step and "shell" not in step)
        ):
            tags.add("execution shape")
        if any(
            s in str(step)
            for s in [
                "steps.",
                "github.action_path",
                "github.action_ref",
                "github.action_repository",
                "GITHUB_ACTION_PATH",
            ]
        ):
            tags.add("other context marker")
    return tags


def collect(store, base, binary, solver, work):
    def guard():
        check(
            sha256(binary.read_bytes()).hexdigest() == COMPILER
            and sha256(solver.read_bytes()).hexdigest() == SOLVER
        )

    guard()
    work.mkdir(mode=0o700)
    features = defaultdict(Counter)
    calls = defaultdict(Counter)
    contrasts = Counter()
    totals = Counter()
    for previous, g, w, _, targets in cohort(store, base):
        kind = targets[0][2]
        files, flags = workflow_files(w, previous)
        content = {h: verified(store / "blobs" / h, h) for h in files.values()}
        get = blobs(store, content)
        wanted = set()
        paths = [(op, routes(g, e, wanted)) for e, op, _ in targets]
        specs = catalogue(g, get, wanted)
        leaf = {e["src"] for e, _, _ in targets}
        owners = {e["ref"] for e in g["edges"] if e.get("dst") in leaf}
        check(len(owners) == 1 and owners <= wanted)
        check(len(specs) == (1 if kind == "workspace" else 2))
        cache = {}

        for bundle in [specs, *({k: v} for k, v in specs.items())]:
            token = frozenset(bundle)
            if token not in cache:
                try:
                    status, reason, grades, _ = attempt(
                        work, binary, solver, flags, files, bundle, content, paths
                    )
                except subprocess.TimeoutExpired:
                    status, reason, grades = "unknown", "timeout", []
                cache[token] = status if status == "flat" else reason
                if status == "flat":
                    totals["flat roots with any target step"] += any(
                        high > 0 for _, high in grades
                    )

        report = {"group": cache[frozenset(specs)]}
        for name, spec in specs.items():
            role = "target" if name in owners else "intermediate"
            rejection = cache[frozenset({name})]
            report[role] = rejection
            label = kind + " " + role + " " + rejection
            features[label]["roots"] += 1
            # SafeLoader to distinguish plain booleans from quoted scalars. No code is evaluated.
            doc = yaml.load(content[spec["sha256"]], Loader=yaml.CSafeLoader)
            features[label].update(description(doc))
            if rejection == "step structure":
                features[label].update(unsupported_step_shape(doc))
            for types in describe_calls(g, get, name):
                calls[label].update(types)
        contrasts[
            kind
            + " / "
            + report["target"]
            + " / "
            + report.get("intermediate", "absent")
            + " / "
            + report["group"]
        ] += 1
        totals["compile attempts"] += len(cache)
        totals["roots"] += 1
        totals["positions"] += len(targets)
    guard()
    check(
        not list(work.iterdir()) and totals["roots"] == 7 and totals["positions"] == 10
    )
    return {
        "tag_order": "family / target / intermediate / combined",
        "first_diagnosis": contrasts,
        "definitions": features,
        "arguments": calls,
        "totals": totals,
    }


if __name__ == "__main__":
    try:
        resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
        os.umask(0o077)
        result = collect(*(Path(v).resolve() for v in sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 - never expose input-dependent errors
        trace = exc.__traceback__
        while trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        print("aggregate unavailable", trace.tb_lineno)
        raise SystemExit(1) from None
    print(json.dumps(result, indent=2, sort_keys=True))
