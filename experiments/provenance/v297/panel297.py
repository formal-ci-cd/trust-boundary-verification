"""Prepare offline YAML pairs with labels recorded before any solver output."""

import csv
import json
import sys
from hashlib import sha256
from pathlib import Path

P = Path(__file__).resolve().parent
PIN = "199d87eca1764861fefa47db3cc91627b66d83af2a50587e6650f7119c62ad5d"
FIELDS = ("context", "saved", "restored", "write", "gain")
SYMBOLS = (
    "pr_placement_context",
    "pr_object_available",
    "pr_object_restored",
    "pr_object_restored_contents_write",
    "pr_artifact_boundary",
)
READ = "{actions: read, contents: read}"
WRITE = "{actions: read, contents: write}"
LOW = "{contents: read}"
HIGH = "{contents: write}"


def permission(value, offset=0):
    return (" " * offset + "permissions: " + value + "\n") if value else ""


def sender(
    job, step, level=None, *, name="notes", publish=True, fail=False, cache=False
):
    op = (
        "        uses: actions/cache/save@v4\n        with: {key: example, path: note.txt}\n"
        if cache
        else f"        uses: actions/upload-artifact@v4\n        with: {{name: {name}, path: note.txt}}\n"
    )
    return (
        f"""  {job}:
    runs-on: ubuntu-latest
{permission(level, 4)}    steps:
      - run: echo note > note.txt
      - id: {step}
        if: {str(publish).lower()}
"""
        + op
        + ("      - run: exit 1\n" if fail else "")
    )


def receiver(
    job, level, *, gate="true", name="notes", foreign=False, fail=False, cache=False
):
    op = (
        "        uses: actions/cache/restore@v4\n        with: {key: example, path: note.txt}\n"
        if cache
        else f"""        uses: actions/download-artifact@v4
        with:
          name: {name}
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
        + ("          repository: synthetic/elsewhere\n" if foreign else "")
    )
    return (
        f"""  {job}:
    runs-on: ubuntu-latest
    if: {gate}
{permission(level, 4)}    steps:
      - id: receive
"""
        + op
        + ("      - run: exit 1\n" if fail else "")
    )


def inputs(k):
    private = k.startswith("B")
    cache = k == "X05"
    sa = {"B01": HIGH, "B02": HIGH, "B04": None, "B05": HIGH, "B06": HIGH}.get(k, LOW)
    src = "name: Publish\non: pull_request\n" + permission(sa) + "jobs:\n"
    src += sender(
        "build",
        "publish",
        LOW if k == "B05" else None,
        publish=k != "C01",
        fail=k in {"C07", "C08"},
        cache=cache,
    )
    if k in {"B06", "B07"}:
        src += sender("unrelated", "publish", LOW if k == "B06" else HIGH, name="other")
    workflow = {"A07": WRITE, "A08": WRITE, "A09": READ}.get(k)
    rights = {
        "A02": READ,
        "A03": HIGH,
        "A04": "read-all",
        "A05": "write-all",
        "A06": "{}",
        "A07": None,
        "A08": "{actions: read}",
        "A10": "{actions: read, issues: write}",
        "C05": READ,
        "C06": READ,
        "X03": READ,
    }.get(k, WRITE)
    gate = {
        "C02": "false",
        "C06": "false",
        "C07": "github.event.workflow_run.conclusion == 'failure'",
        "C08": "github.event.workflow_run.conclusion == 'success'",
    }.get(k, "true")
    dst = (
        """name: ReadNotes
on:
  workflow_run:
    workflows: [Publish]
    types: [completed]
"""
        + permission(workflow)
        + "jobs:\n"
    )
    dst += receiver(
        "review",
        rights,
        gate=gate,
        foreign=k == "X02",
        fail=k == "C09",
        cache=cache,
        name="other" if k == "X04" else "notes",
    )
    if k in {"C05", "C06", "X03"}:
        dst += receiver(
            "second", WRITE, gate="false" if k == "C05" else "true", foreign=k == "X03"
        )
    common = {
        "base_branch": "main",
        "default_branch": "main",
        "runner_os": "Linux",
        "head_branch": "topic",
    }
    cfg = {
        "runs": [
            {**common, "run": "run0", "event": "pull_request", "fork": k != "C04"},
            {
                **common,
                "run": "run1",
                "event": "workflow_run",
                "workflow_present": k != "C03",
            },
        ],
        "repository_visibility": "private" if private else "public",
        "repository_default_write": k == "B04",
        "send_write_tokens": private and k != "B01",
        "operation_outcome": True,
        "cache_inventory_complete": True,
        "disable_cancel_input": True,
        "require_artifact_selection": True,
        "trace_run_pair": [0, 1],
        "trace_pr_placement": "boundary",
        "trace_write_scopes": ["contents"],
    }
    if k == "X01":
        cfg["runs"][1]["head_branch"] = "other"
    return {
        "source.yml": src.encode(),
        "reader.yml": dst.encode(),
        "settings.json": encode(cfg),
    }


def encode(v):
    return (json.dumps(v, sort_keys=True, indent=2) + "\n").encode()


def require(b, desc):
    if not b:
        raise ValueError(desc)


def records():
    with (P / "expected.tsv").open(encoding="utf-8") as f:
        rows = [(r["id"], r["expected"]) for r in csv.DictReader(f, delimiter="\t")]
    keys = [
        f"{tag}{i:02d}"
        for tag, n in [("A", 10), ("B", 7), ("C", 9), ("X", 5)]
        for i in range(1, n + 1)
    ]
    require([k for k, _ in rows] == keys, "input set")
    seen = set()
    out = {}
    for k, v in rows:
        files = inputs(k)
        hashes = {n: sha256(b).hexdigest() for n, b in files.items()}
        sig = tuple(sorted(hashes.items()))
        require(sig not in seen, k)
        seen.add(sig)
        exp = None
        if not k.startswith("X"):
            require(len(v) == 5 and set(v) <= {"0", "1"} and "01" not in v, k)
            exp = [c == "1" for c in v]
        out[k] = {"sha": hashes, "status": v if exp is None else "ok", "expected": exp}
    require(
        {r["status"] for k, r in out.items() if k.startswith("X")}
        == {"empty", "unresolved", "partial", "no-candidate", "outside"},
        "holdouts",
    )
    require(sha256(encode(out)).hexdigest() == PIN, "frozen panel")
    return out


def main(path, audit):
    records_by_id = records()

    def store(p, b):
        if not audit:
            with p.open("xb") as f:
                f.write(b)
        require(p.read_bytes() == b, p)

    if not audit:
        path.mkdir()
    for k in records_by_id:
        d = path / k
        if not audit:
            d.mkdir()
        for n, b in inputs(k).items():
            store(d / n, b)
    store(path / "index.json", encode(records_by_id))
    print("registry", PIN)
    labels = [
        r["expected"] for r in records_by_id.values() if r["expected"] is not None
    ]
    counts = [sum(col) for col in zip(*labels, strict=True)]
    print(dict(zip(FIELDS, counts, strict=True)))


if __name__ == "__main__":
    main(Path(sys.argv[1]), "--audit" in sys.argv)
