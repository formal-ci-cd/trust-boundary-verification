"""Local file oracle. No YAML, SMV, expected labels or external tools as input."""

import io
import json
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from itertools import product
from pathlib import Path

# Command bodies and every argument come from this file, not from a workflow.
COPY = {
    "direct": "true",
    "skip": "if [ blue = amber ]; then echo amber > original; fi",
    "copy": "cp original relay",
    "variable": 'value=$(cat original); echo "$value" > relay',
    "replace": "echo amber > original",
    "recreate": "rm -f original; echo amber > original",
    "control": """if [ "$(cat original)" = amber ]; then echo amber > relay
                  else echo blue > relay; fi""",
}
SINK = {
    "constant": "echo fixed > operation",
    "argument": 'echo "$x" > operation',
    "branch": 'if [ "$x" = amber ]; then echo fixed > operation; fi',
    "flat": 'if [ "$x" = amber ]; then echo amber > operation; else echo amber > operation; fi',
    "inverse": 'if [ "$x" = amber ]; then echo blue > operation; else echo amber > operation; fi',
}


def shell(folder, command):
    subprocess.run(
        ["/bin/sh", "-eu", "-c", command],
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        cwd=folder,
        check=True,
        capture_output=True,
        timeout=5,
    )


def archive(kind, source, destination):
    # One known member, no extraction of external archive paths.
    data = io.BytesIO()
    if kind == "cache":
        with tarfile.open(fileobj=data, mode="w") as tar:
            tar.add(source, arcname="payload", recursive=False)
        data.seek(0)
        with tarfile.open(fileobj=data, mode="r") as tar:
            payload = tar.extractfile("payload").read()
    elif kind == "artifact":
        with zipfile.ZipFile(data, mode="w") as z:
            z.write(source, "payload")
        with zipfile.ZipFile(data) as z:
            payload = z.read("payload")
    else:
        raise ValueError("unknown medium")
    destination.write_bytes(payload)


def line(path):
    b = path.read_bytes()
    if b.count(b"\n") != 1 or not b.endswith(b"\n"):
        raise ValueError("expected exactly one newline")
    return b[:-1].decode("ascii")


def execute(medium, transform, operation, word, access):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        incoming = base / "input"
        incoming.write_bytes((word + "\n").encode("ascii"))
        a, b = base / "stage1", base / "stage2"
        a.mkdir()
        b.mkdir()
        archive(medium, incoming, a / "original")
        shell(a, COPY[transform])
        archive("artifact", a / ("relay" if (a / "relay").exists() else "original"), b / "restored")
        shell(b, "x=$(cat restored); " + SINK[operation])
        record = b / "operation"
        # This is the local experimental policy. No credential or service involved.
        published = base / "publication"
        if access == "write" and record.is_file():
            published.write_bytes(record.read_bytes())
        return dict(
            value=line(b / "restored"),
            called=record.exists(),
            arg=line(record) if record.exists() else None,
            permitted=published.exists(),
            published=line(published) if published.exists() else None,
        )


def run():
    primary = {}
    extra = {}
    for medium, word, access in product(
        ("cache", "artifact"), ("amber", "blue"), ("read", "write")
    ):
        for mode, op in product(COPY, ("argument", "branch", "constant")):
            key = "-".join([medium, mode, op, word, access])
            primary[key] = execute(medium, mode, op, word, access)
        for mode in ("inverse", "flat", "clear"):
            key = "-".join([medium, mode, word, access])
            transform, op = ("recreate", "argument") if mode == "clear" else ("direct", mode)
            extra[key] = execute(medium, transform, op, word, access)
    return dict(primary=primary, extra=extra)


if __name__ == "__main__":
    result = run()
    with Path(sys.argv[1]).open("x") as out:
        json.dump(result, out, sort_keys=True, indent=2)
    print({k: len(v) for k, v in result.items()})
