"""Only inert, generated two-run fixtures. No third-party inputs."""

import itertools
import json
import sys
from hashlib import sha256
from pathlib import Path


def digest(data):
    return sha256(data).hexdigest()


def dump(p, x):
    with p.open("x") as f:
        json.dump(x, f, indent=2, sort_keys=True)
        f.write("\n")


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def bits(*xs):
    return "".join("1" if v else "0" for v in xs)


def inputs(event, fork, producer, consumer):
    runs = [
        {"run": "run0", "event": event, "fork": fork},
        {"run": "run1", "event": "workflow_run", "workflow_present": True},
    ]
    for r in runs:
        r.update(default_branch="main", base_branch="main", runner_os="Linux")
    settings = {
        "cache_inventory_complete": True,
        "runs": runs,
        "repository_visibility": "public",
        "send_write_tokens": False,
        "operation_outcome": True,
        "trace_write_scopes": ["contents"],
    }
    return {
        "source.yml": (
            "name: Parcel\non: "
            + event
            + "\npermissions: {contents: read}\njobs:\n  send:\n    runs-on: ubuntu-latest\n"
            + producer
        ).encode(),
        "reader.yml": (
            "name: Ledger\non:\n  workflow_run:\n    workflows: [Parcel]\n    types: [completed]\njobs:\n  receive:\n    runs-on: ubuntu-latest\n"
            + consumer
        ).encode(),
        "settings.json": json.dumps(settings, sort_keys=True).encode(),
    }


def artifacts():
    for fork, other, upload, delete, fail, strict, fetch, write in itertools.product(
        [False, True], repeat=8
    ):
        key = "A" + bits(fork, other, upload, delete, fail, strict, fetch, write)
        source = f"""    steps:
      - run: echo card > note.txt
      - if: {str(other).lower()}
        uses: actions/upload-artifact@v4
        with:
          name: archive
          path: note.txt
      - if: {str(delete).lower()}
        run: rm -f note.txt
      - if: {str(upload).lower()}
        uses: actions/upload-artifact@v4
        with:
          name: receipt
          path: note.txt
          if-no-files-found: warn
      - if: {str(fail).lower()}
        run: exit 1
"""
        condition = (
            "github.event.workflow_run.conclusion == 'success'" if strict else "true"
        )
        reader = f"""    if: {condition}
    permissions: {{actions: read, contents: {"write" if write else "read"}}}
    steps:
      - if: {str(fetch).lower()}
        uses: actions/download-artifact@v4
        with:
          name: receipt
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
          path: incoming
"""
        target = upload and not delete
        restored = target and fetch and not (strict and fail)
        yield (
            key,
            inputs("pull_request", fork, source, reader),
            {
                "stages": bits(
                    fork,
                    fork and target,
                    fork and restored,
                    fork and restored and write,
                ),
                "any_saved": fork and (other or target),
                "transfer": restored,
            },
        )


def caches():
    modes = [None, "read", "write", "write-only", "none"]

    def mode(m):
        return f"    cache-mode: {m}\n" if m else ""

    for e, event in enumerate(["push", "pull_request", "pull_request_target"]):
        for i, a in enumerate(modes):
            for j, b in enumerate(modes):
                source = (
                    mode(a)
                    + """    steps:
      - run: mkdir -p box && echo 'card' > box/note.txt
      - uses: actions/cache/save@v4
        with:
          path: box/
          key: card
"""
                )
                reader = (
                    mode(b)
                    + """    permissions: {contents: read}
    steps:
      - uses: actions/cache/restore@v4
        with:
          path: box/
          key: card
"""
                )
                save = (
                    event != "pull_request_target"
                    if a is None
                    else a in ("write-only", "write")
                )
                transfer = (
                    save and event != "pull_request" and b in (None, "read", "write")
                )
                yield (
                    f"C{e}{i}{j}",
                    inputs(event, event != "push", source, reader),
                    {"save": save, "transfer": transfer},
                )


def cases():
    yield from artifacts()
    yield from caches()


def plan():
    return {
        k: {"inputs": {n: digest(v) for n, v in files.items()}, "expected": expected}
        for k, files, expected in cases()
    }


if __name__ == "__main__":
    p = Path(sys.argv[1])
    data = plan()
    need(
        len(data) == 331
        and len({tuple(v["inputs"].values()) for v in data.values()}) == len(data),
        "duplicate",
    )
    dump(p, data)
    print(digest(p.read_bytes()))
