"""Inert sender/reader fixtures; never execute any PR or artifact content."""

import re
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v531"))
from check531 import settings
from make531 import files
from observe531 import digest, encode, need

TAGS = [
    "base",
    "read",
    "guard",
    "skip",
    "same",
    "external",
    "both",
    "overwrite",
    "empty",
    "failure",
    "stop",
    "blank",
]


def pair(tag):
    need(tag in TAGS, "case")
    ref = (
        tag
        if tag in ("base", "read", "guard", "overwrite", "empty", "failure")
        else "failure"
        if tag == "stop"
        else "base"
    )
    raw = files()
    source, reader = (
        raw[f"{ref}-{role}.yml"]
        .decode()
        .replace("Sender " + ref, "Sender " + tag)
        .replace("Receiver " + ref, "Receiver " + tag)
        for role in ["source", "reader"]
    )
    if tag == "both":
        source = source.replace("contents: read", "contents: write")
    if tag == "blank":
        source = source.replace("path: note.txt", "path: missing.txt")
    if tag == "stop":
        reader = reader.replace("== 'failure'", "== 'success'")
    if tag == "skip":
        reader = reader.replace(
            "      - name: Receive note",
            "      - name: Receive note\n        if: false",
        ).replace(
            "      - name: Observe note\n        run: cat note/note.txt",
            "      - name: Observe skipped\n        run: echo NOTE-S",
        )
    if tag in ("same", "external"):
        op = "==" if tag == "same" else "!="
        reader = reader.replace(
            "== 'success'",
            "== 'success' && github.event.workflow_run.head_repository.full_name "
            + op
            + " github.repository",
        )
    if tag != "read":
        reader = reader.replace(
            "actions: read, contents: read", "actions: read, contents: write"
        )
    return {"source.yml": source.encode(), "reader.yml": reader.encode()}


def gated(reader, head, slug):
    need(
        re.fullmatch("[0-9a-f]{40}", head)
        and re.fullmatch("[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug),
        "pin",
    )
    need(reader.count(b"\n    if: ") == 1, "job guard")
    g = f"github.event.workflow_run.event == 'pull_request' && github.event.workflow_run.head_repository.full_name == '{slug}' && github.event.workflow_run.head_sha == '{head}' && "
    # This outer condition only narrows execution to the single approved source commit.
    return reader.replace(b"    if: ", b"    if: " + g.encode(), 1)


def cfg(forced=True):
    s = settings("overwrite", forced, True, True)
    s["repository_visibility"] = "public"
    return s


def register():
    return {k: {n: digest(x) for n, x in pair(k).items()} for k in TAGS}


if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.stdout.buffer.write(encode(register()))
    else:
        root = Path(sys.argv[1]) / ".github/workflows"
        root.mkdir(parents=True, exist_ok=True)
        for tag in TAGS:
            reader = len(sys.argv) > 2
            name = "reader.yml" if reader else "source.yml"
            value = pair(tag)[name]
            if reader:
                value = gated(value, *sys.argv[2:])
            with (root / f"{tag}-{name}").open("xb") as f:
                f.write(value)
