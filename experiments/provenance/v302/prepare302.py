"""Paired transfer tests: absent, skipped, literal labels and data-dependent labels."""

import json
import sys
from hashlib import sha256
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v297"))
from panel297 import inputs as base


def config(write):
    files = base("A01")
    reader = files["reader.yml"].decode()
    if not write:
        reader = reader.replace("contents: write", "contents: read")
    return json.loads(files["settings.json"]), files["source.yml"].decode(), reader


def encode(d):
    return (json.dumps(d, sort_keys=True, indent=2) + "\n").encode()


def fmt(cfg, a, b):
    cfg["trace_member_receipts"] = True
    return {
        "source.yml": a.encode(),
        "reader.yml": b.encode(),
        "settings.json": encode(cfg),
    }


def data():
    for create, explicit, writer in product(
        ("file", "skip", "empty"), (False, True), (False, True)
    ):
        c, p, q = config(writer)
        c["upload_file_roots"] = [{"job": 0, "step": 1, "path": "/workspace/note.txt"}]
        p = p.replace("upload-artifact@v4", "upload-artifact@v7").replace(
            "{name: notes, path: note.txt}",
            "{archive: false, "
            + ("name: ignored, " if explicit else "")
            + "path: note.txt}",
        )
        if create == "skip":
            p = p.replace("if: true", "if: false")
        if create == "empty":
            p = p.replace("echo note > note.txt", "echo note > other.txt")
        q = q.replace("download-artifact@v4", "download-artifact@v8").replace(
            "name: notes", "name: note.txt"
        )
        yield (
            f"raw-{create}-{int(explicit)}-{int(writer)}",
            fmt(c, p, q),
            create == "file",
            writer,
        )
    for head, choice, writer in product(
        ("topic", "elsewhere"), ("blue", "green", "unset"), (False, True)
    ):
        c, p, q = config(writer)
        for r in c["runs"]:
            r["head_branch"] = head
        src = """      - id: choose
        env:
          BRANCH: ${{ github.head_ref }}
        run: |
          set -eu
          if [ "$BRANCH" = 'topic' ]; then
            echo 'tag=blue' >> "$GITHUB_OUTPUT"
          else
            echo 'tag=green' >> "$GITHUB_OUTPUT"
          fi
"""
        dst = f"""      - id: choose
        if: {str(choice != "unset").lower()}
        run: echo "tag={choice if choice != "unset" else "blue"}" >> "$GITHUB_OUTPUT"
"""
        name = "item-${{ steps.choose.outputs.tag }}-v"
        p = p.replace("    steps:\n", "    steps:\n" + src).replace(
            "{name: notes, path: note.txt}", "{name: '" + name + "', path: note.txt}"
        )
        q = q.replace("    steps:\n", "    steps:\n" + dst).replace(
            "name: notes", "name: " + name
        )
        arrived = choice == ("blue" if head == "topic" else "green")
        yield f"names-{head}-{choice}-{int(writer)}", fmt(c, p, q), arrived, writer


def cases():
    return {
        k: {
            "files": {n: sha256(v).hexdigest() for n, v in y.items()},
            "expected": [hit, hit and write, hit and write, hit],
        }
        for k, y, hit, write in data()
    }


if __name__ == "__main__":
    c = cases()
    print(
        sha256(encode(c)).hexdigest(),
        len(c),
        [sum(vals) for vals in zip(*(x["expected"] for x in c.values()), strict=True)],
    )
