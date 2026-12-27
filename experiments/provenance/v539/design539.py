"""Prespecified terminal state table for inert two-run workflow controls."""

import hashlib
import itertools
import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v534"))
from check534 import DOWN, UP, ensure

# Table independent of the compiler, its IR and the generated CTL. (conclusion, retained slot)
TABLE = {
    "once": ("success", 0),
    "omitted": ("success", None),
    "empty": ("success", None),
    "warn": ("success", 0),
    "replace": ("success", 1),
    "conflict": ("failure", 0),
    "tolerate": ("success", 0),
    "post": ("failure", 1),
}
VARIANTS = {
    "base": (True, True, True),
    "read": (True, True, False),
    "skip": (False, True, True),
    "deny": (True, False, True),
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def encode(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n").encode()


def text(mode, gate, run, fetch, write):
    def upload(path, *args):
        return (
            "\n".join(
                [
                    f"      - uses: {UP}",
                    *["        " + line for line in args],
                    f"        with: {{name: note, path: {path}}}",
                ]
            )
            + "\n"
        )

    a = """name: Notebook
on: pull_request
jobs:
  send:
    runs-on: ubuntu-latest
    permissions: {contents: read}
    steps:
      - run: echo alpha > note.txt
"""
    if mode == "post":
        a += upload("missing.txt").replace(
            "path: missing.txt", "path: missing.txt, if-no-files-found: error"
        )
        a += upload("note.txt", "if: always()")
    elif mode == "omitted":
        a += upload("note.txt", "if: false")
    elif mode == "empty":
        a += upload("missing.txt")
    else:
        a += upload("note.txt")
        if mode != "once":
            a += "      - run: echo beta > note.txt\n"
            if mode in ("warn", "replace"):
                a += upload("missing.txt" if mode == "warn" else "note.txt").replace(
                    "path: ", "overwrite: true, path: "
                )
            else:
                ensure(mode in ("conflict", "tolerate"), mode)
                a += upload(
                    "note.txt",
                    *(["continue-on-error: true"] if mode == "tolerate" else []),
                )
    guard = (
        "true"
        if gate == "either"
        else f"github.event.workflow_run.conclusion == '{gate}'"
    )
    b = f"""name: Shelf
on:
  workflow_run:
    workflows: [Notebook]
    types: [completed]
jobs:
  collect:
    if: {guard}
    runs-on: ubuntu-latest
    permissions: {{contents: {"write" if write else "read"}, actions: {"read" if fetch else "none"}}}
    steps:
      - uses: {DOWN}
        if: {str(run).lower()}
        with:
          name: note
          path: shelf
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
    return {"source.yml": a.encode(), "reader.yml": b.encode()}


def inputs(mode, gate, run, fetch, write, fork):
    cfg = json.loads(
        (V.parents[1] / "examples/receipt-receiver/settings.json").read_bytes()
    )
    cfg["runs"][0]["fork"] = fork
    cfg.update(
        assume_overwrite_delete=True,
        classify_completions=False,
        classify_receipts=False,
    )
    return {**text(mode, gate, run, fetch, write), "settings.json": encode(cfg)}


def expect(mode, gate, run, fetch, write, fork):
    status, slot = TABLE[mode]
    started = gate in ("either", status)
    took = started and run and fetch and slot is not None
    return {
        "stored0": slot == 0,
        "stored1": slot == 1,
        "sender_failed": status == "failure",
        "started": started,
        "restored0": took and slot == 0,
        "restored1": took and slot == 1,
        "restored": took,
        "external": took and fork,
        "boundary": took and fork and write,
        "terminal_tuple": True,
        "different_tuple": False,
    }


def key(mode, gate, *args):
    return mode + "-" + gate + "-" + "".join(str(int(x)) for x in args)


def cases():
    return itertools.product(
        TABLE, ("success", "failure", "either"), *([(False, True)] * 4)
    )


def register():
    results = {}
    for spec in cases():
        y = inputs(*spec)
        results[key(*spec)] = {
            "expected": expect(*spec),
            "sha": {n: sha(b) for n, b in y.items()},
        }
    ensure(len(results) == 384, "grid")
    return results


def validate():
    reg = register()
    ensure(encode(reg) == (D / "frozen.json").read_bytes(), "registration drift")
    return reg


if __name__ == "__main__":
    if sys.argv[1:] == ["--freeze"]:
        with (D / "frozen.json").open("xb") as f:
            f.write(encode(register()))
    print("frozen", len(validate()))
