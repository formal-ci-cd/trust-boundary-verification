"""Generate a closed set of literal-marker workflows. No checkout or payload execution."""

import argparse
import hashlib
import json
from pathlib import Path

HOME = Path(__file__).resolve().parent
UP = "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02"
DOWN = "actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093"


def operation(label, path="note.txt", artifact="note", extra="", opts=""):
    return f"""      - name: {label}
{extra}        uses: {UP}
        with:
          name: {artifact}
          path: {path}
          retention-days: 1
{opts}"""


def write(marker):
    return f"""      - name: Prepare {marker}
        run: echo {marker} > note.txt
"""


def reader(tag, artifact="note", condition="success", permission="read"):
    if condition == "off":
        cond = "false"
    else:
        cond = f"github.event.workflow_run.conclusion == '{condition}'"

    def step(a):
        return f"""      - name: Receive {a}
        uses: {DOWN}
        with:
          name: {a}
          path: {a}
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
      - name: Observe {a}
        run: cat {a}/note.txt
"""

    return f"""name: Receiver {tag}
on:
  workflow_run:
    workflows: [Sender {tag}]
    types: [completed]
jobs:
  collect:
    if: {cond}
    runs-on: ubuntu-latest
    timeout-minutes: 3
    permissions: {{actions: read, contents: {permission}}}
    steps:
""" + "".join(step(a) for a in artifact.split(","))


def job(label, body, extra=""):
    return (
        f"""  {label}:
    runs-on: ubuntu-latest
    timeout-minutes: 3
{extra}    steps:
"""
        + body
    )


def producer(tag, body):
    return (
        f"""name: Sender {tag}
on: pull_request
permissions:
  contents: read
jobs:
"""
        + body
    )


REPLACE = "          overwrite: true\n"
EMPTY = "          if-no-files-found: error\n"
TOL = "        continue-on-error: true\n"


def cases():
    first = write("NOTE-A") + operation("Store")
    yield "base", job("send", first), reader("base", "note", "success", "write")
    yield "read", job("send", first), reader("read")
    yield "absent", job("send", first), reader("absent", "other")
    yield (
        "overwrite",
        job("send", first + write("NOTE-B") + operation("Replace", opts=REPLACE)),
        reader("overwrite"),
    )
    yield (
        "empty",
        job("send", first + operation("No input", path="absent.txt", opts=REPLACE)),
        reader("empty"),
    )
    yield (
        "collision",
        job("send", first + write("NOTE-B") + operation("Duplicate", extra=TOL)),
        reader("collision"),
    )
    yield (
        "failure",
        job(
            "send",
            first
            + operation("Missing", path="absent.txt", artifact="missing", opts=EMPTY)
            + operation("Omitted", artifact="skipped")
            + operation(
                "Post failure", artifact="post", extra="        if: always()\n"
            ),
        ),
        reader("failure", "note,post", "failure", "write"),
    )
    yield "guard", job("send", first), reader("guard", "note", "failure", "write")
    yield (
        "matrix",
        job(
            "produce",
            write("NOTE-M") + operation("Store", artifact="note-${{ matrix.slot }}"),
            "    strategy:\n      matrix:\n        slot: [first, second]\n",
        )
        + job(
            "finish",
            write("NOTE-F") + operation("Finish", artifact="final"),
            "    needs: [produce]\n",
        ),
        reader("matrix", "note-first,note-second,final"),
    )
    yield (
        "parallel",
        job("left", write("NOTE-L") + operation("Left", opts=REPLACE))
        + job("right", write("NOTE-R") + operation("Right", opts=REPLACE)),
        reader("parallel", "note", "success"),
    )
    yield (
        "call",
        "  invoke:\n    uses: ./.github/workflows/library.yml\n",
        reader("call"),
    )


def files():
    out = {
        "library.yml": "name: Text library\non: workflow_call\njobs:\n"
        + job("nested", write("NOTE-C") + operation("Store"))
    }
    for tag, body, receive in cases():
        out[f"{tag}-source.yml"] = producer(tag, body)
        out[f"{tag}-reader.yml"] = receive
    return {k: s.encode() for k, s in out.items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--create", type=Path)
    args = parser.parse_args()
    root = args.create or HOME / "workflows"
    src = files()
    if args.create:
        root.mkdir(parents=True, exist_ok=True)
        for k, b in src.items():
            with (root / k).open("xb") as f:
                f.write(b)
    if {x.name: x.read_bytes() for x in root.glob("*.yml")} != src:
        raise ValueError(root)
    print(
        json.dumps(
            {k: hashlib.sha256(v).hexdigest() for k, v in src.items()}, sort_keys=True
        )
    )


if __name__ == "__main__":
    main()
