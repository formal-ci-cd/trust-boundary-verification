"""Reference by enumeration of complete inert histories, no SMV or Rust."""

import hashlib
import itertools
import json
import sys
from collections import defaultdict
from pathlib import Path


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def frozen(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


def dump(path, data):
    with path.open("xb") as f:
        f.write(frozen(data))


def reference(sequence, gate, write):
    buckets = [defaultdict(set) for _ in range(1 + len(sequence))]
    outcome = set()
    for topic in [False, True]:
        for choice in itertools.product([False, True], repeat=len(sequence)):
            # Each tuple is a complete possible history. A failed write
            # preserves the incumbent; the first upload cannot fail here.
            present = 0
            failed = False
            groups = [(0, (topic,))]
            history = [topic]
            for pos, (kind, delete) in enumerate(zip(sequence, choice, strict=True), 1):
                if (
                    kind == "S"
                    or (kind == "T" and not topic)
                    or (failed and kind != "A")
                ):
                    history.append("skip")
                elif kind == "C" or not delete:
                    history.append("conflict")
                    failed |= kind not in ["T", "K"]
                else:
                    present = pos
                    history.append("saved")
                    groups.append((pos, tuple(history)))
            delivered = set()
            if gate == "all" or (gate == "failure") == failed:
                delivered.add(present)
                outcome.add(present)
            for pos, prefix in groups:
                buckets[pos][prefix].update(delivered)
    exp = {}
    for i, section in enumerate(buckets):
        exp[f"save{i}"] = bool(section)
        exp[f"get{i}"] = i in outcome
        exp[f"write{i}"] = i in outcome and write
        for j in range(i + 1, len(buckets)):
            exp[f"at{i}_{j}"] = bool(section)
            exp[f"pair{i}_{j}"] = any({i, j} <= v for v in section.values())
            exp[f"both{i}_{j}"] = False
    return exp


def material(seq, gate, write):
    n = len(seq) + 1
    src = """name: ParcelSeries
on: pull_request
permissions: {contents: read}
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
"""
    for i in range(n):
        src += f"      - run: echo value{i} > sample{i}.txt\n"
    for i, kind in enumerate("C" + seq):
        guard = {"A": "always()", "T": "github.head_ref == 'topic'", "S": "false"}.get(
            kind, "true"
        )
        src += f"""      - if: {guard}
        uses: actions/upload-artifact@v4
        continue-on-error: {str(kind in ("K", "T")).lower()}
        with:
          name: sample
          path: sample{i}.txt
          overwrite: {str(kind not in ("S", "C")).lower()}
"""
    test = (
        "true" if gate == "all" else f"github.event.workflow_run.conclusion == '{gate}'"
    )
    receive = f"""name: ReadSeries
on:
  workflow_run:
    workflows: [ParcelSeries]
    types: [completed]
jobs:
  inspect:
    runs-on: ubuntu-latest
    if: {test}
    permissions: {{actions: read, contents: {"write" if write else "read"}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: sample
          path: inbox
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
"""
    runs = [
        {"run": "run0", "event": "pull_request", "fork": True},
        {"run": "run1", "event": "workflow_run", "workflow_present": True},
    ]
    for r in runs:
        r.update(base_branch="main", default_branch="main", runner_os="Linux")
    scenario = {
        "runs": runs,
        "cache_inventory_complete": True,
        "require_artifact_selection": True,
        "trace_write_scopes": ["contents"],
        "send_write_tokens": False,
        "operation_outcome": True,
        "repository_visibility": "public",
    }
    return {
        "source.yml": src.encode(),
        "reader.yml": receive.encode(),
        "settings.json": frozen(scenario),
    }


def plan():
    out = {}
    for length in (2, 3):
        for values in itertools.product("SCRKTA", repeat=length):
            for gate, write in itertools.product(
                ("all", "success", "failure"), [False, True]
            ):
                args = ["".join(values), gate, write]
                files = material(*args)
                out[f"{args[0]}-{gate}-{int(write)}"] = {
                    "args": args,
                    "files": {n: sha(b) for n, b in files.items()},
                    "expected": reference(*args),
                }
    require(
        len(out)
        == len(
            {(r["files"]["source.yml"], r["files"]["reader.yml"]) for r in out.values()}
        )
        == 1512,
        "unique pairs",
    )
    return out


if __name__ == "__main__":
    data = plan()
    dump(Path(sys.argv[1]), data)
    print(len(data), sha(frozen(data)))
