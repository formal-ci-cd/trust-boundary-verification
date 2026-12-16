"""Independently regenerate the 12 existing byte fixtures, including the setup bindings."""

import difflib
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cases():
    root = Path("benchmarks/corpus-sat")
    a16 = [root / "a16-w-pr.yml", root / "a16-w-consume.yml"]
    a20 = [root / "a20-combined.yml"]
    unity = [Path("benchmarks/corpus/oss-unity-windows/.github/workflows/unity-builder.yml")]
    opts = {
        "operation_outcome": True,
        "runs": [
            {
                "run": "run0",
                "event": "pull_request",
                "fork": False,
                "base_branch": "main",
                "default_branch": "main",
            }
        ],
    }
    yield "plain-a16", a16, {}, False
    yield "plain-a20", a20, {}, False
    yield "unity", unity, {}, False
    yield "inventory-a16", a16, {}, False
    yield "inventory-a20", a20, opts, False
    yield "inventory-saturation", a20, opts, True
    yield (
        "inventory-placement",
        [root / "placement-edge.yml"],
        {"operation_outcome": True, "runs": [{"run": "run0", "event": "push", "fork": False}]},
        False,
    )
    for i, (rel, prefix) in enumerate(
        [
            ("node-v4", "node-cache-Linux-x64-npm-"),
            ("python-pip", "setup-python-Linux-x64-python-3.12.0-pip-"),
            ("go", "setup-go-Linux-x64-ubuntu24.04-go-1.23.0-"),
            ("dotnet", "dotnet-cache-Linux-"),
            ("java-maven", "setup-java-Linux-x64-maven-"),
        ]
    ):
        path = Path("benchmarks/corpus-setup-restore") / (rel + ".yml")
        ref = re.search(r"uses:\s*(actions/setup-[\w@.-]+)", path.read_text())[1]
        rev = json.loads(
            Path(
                "assets/setup-node-references.json"
                if i == 0
                else "assets/setup-cache-references.json"
            ).read_text()
        )["references"][ref]["revision"]
        binding = {
            "run": "run0",
            "job": "test",
            "source": f"{path}:jobs.test.steps[0]",
            "workflow_sha256": sha(path),
            "action_revision": rev,
            "path": "/runner-home/cache" if i < 4 else "/runner-home/.m2/repository",
            "primary_key": prefix + chr(97 + i) * 64,
            "version": "fixture-version",
            "evidence": "合成対照の明示仮定．実repositoryの観測ではない",
        }
        yield "setup-" + rel, [path], {"setup_cache_bindings": [binding]}, False


def main(before, after, d):
    d.mkdir()
    rows = {}
    for k, paths, opts, saturation in cases():
        target = d / k
        target.mkdir()
        f = target / "opts.json"
        f.write_text(json.dumps(opts))
        outputs = []
        for label, b in [("before", before), ("after", after)]:
            dest = target / (label + ".smv")
            args = [b, "compile", *paths, "--scenario", f, "--output", dest]
            if saturation:
                args += ["--saturation"]
            subprocess.run(args, check=True, capture_output=True)
            outputs.append((dest, dest.with_suffix(".smv.map.json")))
        row = {}
        for kind, i in [("smv", 0), ("map", 1)]:
            a, b = [x[i] for x in outputs]
            diff = list(
                difflib.unified_diff(a.read_text().splitlines(), b.read_text().splitlines(), n=0)
            )
            (target / (kind + ".diff")).write_text("\n".join(diff))
            row[kind] = [sha(a), sha(b)]
            if diff:
                print(k, kind, sha(a)[:8], sha(b)[:8], len(diff))
        rows[k] = row
    (d / "rows.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
