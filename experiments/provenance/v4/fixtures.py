"""Synthetic YAML only. No public workflow is accepted or dispatched by this generator."""

import hashlib
import json
import sys
from pathlib import Path

EXPR = "${{ env.ROOT }}"
# (shape, lines, source, destination). No expected result depends on compiler output.
FORMS = {
    "literal": ("dist/a.txt", "dist/a.txt"),
    "expr": (EXPR + "/a.txt", "dist/a.txt"),
    "glob": ("dist/*.txt", "dist/a.txt"),
    "multi": ("dist/a.txt\ndist/b.txt", "dist/a.txt"),
    "multi-glob": ("dist/*.txt\ndist/*.log", "dist/a.txt"),
    "expr-glob": (EXPR + "/*.txt", "dist/a.txt"),
    "multi-expr-glob": (EXPR + "/*.txt\ndist/*.log", "dist/a.txt"),
    "exclude": ("dist/*.txt\n!dist/b.txt", "dist/a.txt"),
    "multi-expr": (EXPR + "/a.txt\ndist/b.txt", "dist/a.txt"),
    "tmp": ("/tmp/build/a.txt", "/tmp/build/a.txt"),
    "tmp-glob": ("/tmp/build/*.txt", "/tmp/build/a.txt"),
    "tmp-exclude": ("/tmp/build/*.txt\n!/tmp/build/b.txt", "/tmp/build/a.txt"),
    "relative": ("./dist/a.txt", "dist/a.txt"),
    "workspace": ("${{github.workspace}}/dist/a.txt", "dist/a.txt"),
    "single-dir": ("dist/", "dist/a.txt"),
    "runner": ("${{ runner.temp }}/box/a.txt", "/tmp/runner/box/a.txt"),
}
VERSIONS = {
    "upload": ["v4", "v5", "v6", "v7", "v4.5.0", "v4.6.0"],
    "download": [
        "v4",
        "v5",
        "v6",
        "v7",
        "v8",
        "v4.1.8",
        "3e5f45b2cfb9172054b4087a40e8e0b5a5461e7c",
    ],
    "cache": [
        "v3",
        "v4",
        "v5",
        "v6",
        "v4.2.0",
        "v4.2.3",
        "9255dc7a253b0ccc959486e2bca901246202afeb",
        "cdf6c1fa76f9f475f3d7449005a359c84ca0f306",
    ],
    "split": ["v4", "v5", "v6", "668228422ae6a00e4ad889ee87cd7109ec5666a7"],
}
SETUP = {
    "node": ("v7", "npm", "node-cache-Linux-x64-npm-", "/workspace/cache"),
    "python": ("v7", "pip", "setup-python-Linux-x64-python-3.12.0-pip-", "/workspace/cache"),
    "go": ("v7", "true", "setup-go-Linux-x64-ubuntu24.04-go-1.23.0-", "/workspace/cache"),
    "dotnet": ("v6", "true", "dotnet-cache-Linux-", "/workspace/cache"),
    "java": ("v6", "maven", "setup-java-Linux-x64-maven-", "/runner-home/.m2/repository"),
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def workflow(kind, version, form, variant):
    cache = kind in ("cache", "split")
    save = (
        ("actions/cache" if kind == "cache" else "actions/cache/save")
        if cache
        else "actions/upload-artifact"
    )
    restore = "actions/cache/restore" if cache else "actions/download-artifact"
    sv = version if kind != "download" else "v4"
    rv = version if kind in ("download", "split") else "v4"
    path, src = FORMS[form]
    folder = src.rsplit("/", 1)[0]
    alt = folder + "/b.txt"
    param = "key" if cache else "name"
    dest = src if cache else "restored/a.txt"
    rpath = path if cache else "restored"
    if variant == "different":
        rname = "other"
    else:
        rname = "trial"
    skip = "\n        if: false" if variant == "skip" else ""
    extras = ""
    if variant == "hidden":
        src = folder + "/.hidden"
        path = folder + "/"
    if variant == "lookup":
        extras = "\n          lookup-only: true"
    generate = f"mkdir -p {folder}\n          echo amber > {src}"
    if form in ("exclude", "tmp-exclude"):
        generate += f"\n          echo blue > {alt}"
    if variant == "empty":
        generate = "echo ready"
    if variant == "miss":
        generate = "mkdir -p dist\n          echo amber > dist/a.txt"

    def fmt(x):
        return "|\n            " + "\n            ".join(x.splitlines())

    body = f"""on: push
env:
  ROOT: dist
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: |
          {generate}
      - uses: {save}@{sv}{skip}
        with:
          {param}: trial
          path: {fmt(path)}
  read:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: {restore}@{rv}
        with:
          {param}: {rname}{extras}
          path: {fmt(rpath)}
      - run: cat {dest}
"""
    expected = {
        "build": True,
        "save": variant in ("positive", "different", "lookup"),
        "receive": variant == "positive",
    }
    if variant == "positive":
        expected.update(value=True, wrong=False)
    if form in ("exclude", "tmp-exclude"):
        expected["excluded"] = False
    return body, expected


def create(dest):
    dest.mkdir()
    metadata = json.loads(Path("assets/setup-cache-references.json").read_text())["references"]
    data = {}

    def store(label, yaml, expect, extra=None):
        d = dest / label
        d.mkdir()
        (d / "main.yml").write_text(yaml)
        opts = {
            "operation_outcome": True,
            "cache_inventory_complete": True,
            "runs": [
                {"run": "run0", "event": "push", "base_branch": "main", "default_branch": "main"}
            ],
        }
        if extra:
            opts.update(extra)
        scenario = json.dumps(opts, sort_keys=True, indent=2)
        (d / "scenario.json").write_text(scenario)
        data[label] = {
            "yaml": sha(yaml.encode()),
            "scenario": sha(scenario.encode()),
            "expected": expect,
        }

    for medium in ["upload", "split"]:
        for form in FORMS:
            for variant in ["positive", "skip"]:
                store(f"path-{medium}-{form}-{variant}", *workflow(medium, "v4", form, variant))
    for kind, refs in VERSIONS.items():
        for ref in refs:
            for v in ["positive", "different"]:
                store(f"version-{kind}-{ref}-{v}", *workflow(kind, ref, "literal", v))
    for kind in ["upload", "split"]:
        for v, form in [("miss", "tmp"), ("empty", "literal")] + (
            [("hidden", "single-dir")] if kind == "upload" else [("lookup", "literal")]
        ):
            store(f"control-{kind}-{v}", *workflow(kind, "v4", form, v))
    for name, (tag, manager, prefix, path) in SETUP.items():
        ref = "actions/setup-" + name + "@" + tag
        for v in ["observed", "skip", "unbound", "off"]:
            cond = "\n        if: false" if v == "skip" else ""
            cache = manager if v != "off" else ("false" if name in ["go", "dotnet"] else "''")
            opt = "\n          package-manager-cache: false" if name == "node" else ""
            body = f"""on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: {ref}{cond}
        with:
          cache: {cache}{opt}
      - run: |
          mkdir -p {path}
          echo amber > {path}/a.txt
"""
            env = {}
            if v in ("observed", "skip"):
                env["setup_cache_bindings"] = [
                    {
                        "run": "run0",
                        "job": "build",
                        "source": "main.yml:jobs.build.steps[0]",
                        "workflow_sha256": sha(body.encode()),
                        "action_revision": metadata[ref]["revision"],
                        "path": path,
                        "primary_key": prefix + "a" * 64,
                        "version": "fixture-version",
                        "evidence": "Synthetic path, key and version from the test design",
                    }
                ]
            expected = {"build": True}
            if v in ("observed", "skip"):
                expected.update(save=v == "observed", early=False)
            else:
                expected.update(unresolved=v == "unbound", has_object=False)
            store("setup-" + name + "-" + v, body, expected, env)
    (dest / "index.json").write_text(json.dumps(data, sort_keys=True, indent=2))
    print(len(data), sha((dest / "index.json").read_bytes()))


if __name__ == "__main__":
    create(Path(sys.argv[1]))
