"""Inert two-run finite test family. No repository input or payload."""

import hashlib, json, itertools, sys
from pathlib import Path


def sha(s):
    return hashlib.sha256(s).hexdigest()


def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":")).encode()


def fixture(x, original=False):
    art = x["medium"] == "artifact"
    event = "push" if x["origin"] == "main" else "pull_request"
    put = "upload-artifact" if art else "cache/save"
    take = "download-artifact" if art else "cache/restore"
    src = "name: example" if art else "key: example"
    dest = "inbox" if art else "container"
    token = (
        "\n          run-id: ${{ github.event.workflow_run.id }}\n          github-token: ${{ github.token }}"
        if art
        else ""
    )
    label = x["label"]
    path = dest + "/sample.txt"
    after = {
        "keep": "echo finished",
        "delete": "rm " + path,
        "overwrite": "echo local > " + path,
        "other": "echo local > untouched.txt",
    }[x["after"]]

    def flag(k):
        return str(x[k]).lower()

    producer = f"""name: ExampleSource
on: {event}
permissions: {{contents: read}}
jobs:
  source:
    runs-on: ubuntu-latest
    steps:
      - if: {flag("create")}
        run: echo {label} > container/sample.txt
      - if: {flag("save")}
        uses: actions/{put}@v4
        with:
          {src}
          path: container/
"""
    receiver = f"""name: ExampleReader
on:
  workflow_run:
    workflows: [ExampleSource]
    types: [completed]
permissions: {{actions: read, contents: {x["permission"]}}}
jobs:
  reader:
    runs-on: ubuntu-latest
    steps:
      - if: {flag("receive")}
        uses: actions/{take}@v4
        with:
          {src}
          path: {dest}{"" if art or original else "/"}{token}
      - run: {after}
"""
    opts = dict(
        operation_outcome=True,
        cache_inventory_complete=True,
        repository_visibility="public",
        trace_write_scopes=["contents"],
        runs=[
            dict(
                run="run0",
                event=event,
                fork=x["origin"] == "fork",
                base_branch="main",
                default_branch="main",
                runner_os="Linux",
            ),
            dict(
                run="run1",
                event="workflow_run",
                workflow_present=x["enabled"],
                base_branch="main",
                default_branch="main",
                runner_os="Linux",
            ),
        ],
    )
    return {
        "source.yml": producer.encode(),
        "reader.yml": receiver.encode(),
        "settings.json": canonical(opts),
    }


def reference(x):
    # Sequential reference computed before any compilation.
    ws = {}
    if x["create"]:
        ws["sample.txt"] = x["label"]
    stored = ws.copy() if x["save"] else {}
    visible = x["medium"] == "artifact" or x["origin"] == "main"
    received = stored.copy() if x["enabled"] and x["receive"] and visible else {}
    current = received.copy()
    if x["after"] in ("overwrite", "delete"):
        current.pop("sample.txt", None)
    marker = "sample.txt" in received
    return dict(
        initial=True,
        save=bool(stored),
        receipt=marker,
        place=marker,
        kept=bool(current),
        orphan=False,
        source_fork=marker and x["origin"] == "fork",
        scope=marker and x["origin"] == "fork" and x["permission"] == "write",
    )


def inputs():
    dims = dict(
        medium=["artifact", "cache"],
        origin=["fork", "internal", "main"],
        create=[True, False],
        save=[True, False],
        enabled=[True, False],
        receive=[True, False],
        permission=["read", "write"],
        after=["keep", "delete", "overwrite", "other"],
        label=["amber", "blue"],
    )
    for v in itertools.product(*dims.values()):
        yield dict(zip(dims, v, strict=True))


def generate():
    data = {}
    for i, x in enumerate(inputs()):
        data[f"case{i:04d}"] = dict(
            options=x,
            files={k: sha(v) for k, v in fixture(x).items()},
            expected=reference(x),
        )
    return data


if __name__ == "__main__":
    data = generate()
    path = Path(sys.argv[1])
    with path.open("xb") as f:
        f.write(canonical(data))
    print(len(data), sha(path.read_bytes()), flush=True)
